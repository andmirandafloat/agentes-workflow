# Guía de pruebas por escenario

Referencia rápida extraída del [plan de desarrollo con agentes](plan-desarrollo-con-agentes.md) (v1.4). Resume **qué pruebas aplicar** y **en qué escenarios**, para consultar al planear o revisar un cambio. La lee quien conduce el cambio; los subagentes no la leen: reciben el brief del cambio y [`reglas-revisor.md`](reglas-revisor.md) (ver [Consumo de tokens](#consumo-de-tokens-reglas-para-los-agentes)).

---

## Cómo elegir las pruebas de un cambio

1. **Identifica todos los tipos que toca el cambio.** Si un cambio toca varios tipos (por ejemplo `API + LOG + DAT`), se aplica la **unión** de las pruebas de cada tipo.
2. **Determina el nivel de riesgo** con hechos del alcance o del diff (tabla siguiente).
3. **Aplica la base + las pruebas de la matriz de escenarios**, ajustando según el riesgo.

### Base obligatoria (todo cambio no trivial)

- **Pruebas de ejemplo** derivadas de la especificación (criterios de aceptación, invariantes y bordes), nunca copiando lo que ya hace el código.
- **Suite existente** (unitarias e integración) en verde y **análisis estático**.
- **Cobertura:** umbral del build y **90 % sobre las líneas nuevas o modificadas** del diff (las exclusiones del reporte no eximen de probar).
- **Reglas de arquitectura:** corren en todo build donde el repo las tenga configuradas.

---

## Efecto del riesgo en las pruebas

| Riesgo | Cuándo aplica (basta cumplir una condición) | Qué agrega a las pruebas |
| --- | --- | --- |
| **Alto** | Mueve o calcula dinero o saldos. Toca autenticación, autorización, secretos o datos personales. Rompe un contrato consumido por otro servicio o por el front. Migración de datos. Escrituras concurrentes sobre el mismo registro. No se revierte con un despliegue. *(También sube un nivel si falta la herramienta del repo para correr una prueba obligatoria que cubre justo lo que toca el cambio).* | - Pasa a **obligatorio** solo lo **recomendado** que cubre el hecho que hizo alto el riesgo (dinero → mutación; escrituras concurrentes → concurrencia; migración → diferenciales). Lo demás sigue recomendado.<br>- **Un solo subagente a ciegas** (solo especificación y firmas, sin ver la implementación) escribe ejemplos, propiedades y fuzzing antes de codificar; una persona los aprueba.<br>- **Revisión adversarial con 2 revisores independientes** sobre el brief (seguridad/datos, y concurrencia si hay estado compartido o corrección/bordes si no; si mueve dinero **y** hay estado compartido, se suma un 3.º de corrección/bordes, el único caso con tres) **+ juez** que reproduce los hallazgos de gravedad alta y media con una prueba. |
| **Medio** | Lógica sin dinero. Endpoint, consumidor, cron o integración nuevos. Agrega un campo opcional a un contrato externo sin romperlo. Cambio de esquema sin migración de datos. Consulta sobre tabla grande (> 1 millón de filas). Subida de framework o runtime. Afloja un control (validación, lint, umbral). Diff > ~400 líneas de código de producción que no se puede partir. | - **Revisión adversarial con 1 revisor** (lente según tipo: concurrencia si hay estado compartido, seguridad si es `SEG`/`API`, o corrección y bordes) **+ juez**.<br>- En un repo en **modo determinista** (con mutación con herramienta, diff de contrato y base real): `/code-review` + mutación sobre el diff con umbral + diff de contrato, salvo `SEG`, estado compartido o consumidor, cron o integración nuevos (`MSG`/`INT`). |
| **Bajo** | Lo demás. | - Sin revisión adversarial con juez; basta revisión normal (`/code-review` o equivalente). |

---

## Matriz de pruebas por escenario (tipo de cambio)

| Tipo | Escenario (cuándo aplica) | Pruebas obligatorias | Pruebas recomendadas *(obligatorias en riesgo alto solo si cubren el hecho que lo hizo alto)* |
| --- | --- | --- | --- |
| **API** | Endpoint nuevo o cambio en request, response, validaciones, webhook o gRPC | - **Contrato** actualizado y validado por compatibilidad.<br>- **Fuzzing de API** si cambia lo que acepta (basura pura + casi válidas con credenciales de prueba).<br>- **Pruebas negativas de autorización por recurso** (otro perfil, sin token, token vencido).<br>- **Idempotencia** si es `POST` con efecto (misma clave repetida = 1 efecto).<br>- Revisión de seguridad si es endpoint nuevo o cambia quién llama / qué devuelve. | - **Mutación** sobre el diff.<br>- **Carga y volumen** si es ruta de alto volumen. |
| **LOG** | Lógica de negocio: reglas, validaciones, cálculos, estados | - **Propiedades** cuando exista una regla universal o invariante.<br>- **Mutación** sobre el diff en lógica crítica (dinero, permisos, validaciones). | - **Concurrencia** si comparte estado.<br>- **Metamórficos** si no existe una única respuesta exacta. |
| **DAT** | Esquema, migración de datos o consultas nuevas/modificadas | - **Pruebas contra el motor de base real** (no BD en memoria distinta ni mocks) validando constraints (`NOT NULL`, `UNIQUE`, FK, `CHECK`).<br>- Revisión de esquema/migración y detección de N+1.<br>- **`EXPLAIN`** de consultas nuevas sobre tablas grandes (en QA, solo lectura). | - **Diferenciales** entre origen y destino (conteos y sumas por llave) si es migración de datos.<br>- **Concurrencia** si agrega bloqueo o constraint nuevo. |
| **MSG** | Consumidores, productores, crons, schedulers, pipelines | - **Idempotencia:** el mismo mensaje N veces produce un solo efecto.<br>- **Tolerancia al desorden** (p. ej. cierre antes de creación).<br>- **Mensaje venenoso:** rechazo sin ciclar y envío a dead letter.<br>- **Fuzzing del payload** del consumidor. | - **Concurrencia:** dos ejecuciones simultáneas del cron o dos réplicas.<br>- Entrega duplicada y fuera de orden simulada en la prueba del consumidor.<br>- **Carga y volumen.** |
| **INT** | Cliente HTTP, SDK o adaptador hacia otro sistema | - **Caos y resiliencia:** timeout, corte de conexión, `200` con basura o error dentro, fallo después del efecto.<br>- **Timeouts explícitos** y **reintentos idempotentes** contra respuestas simuladas versionadas del proveedor. | - **Diferenciales** si reemplaza a otra integración. |
| **PAR** | Lectura o escritura de CSV, XML/SOAP, Excel, PDF o binarios | - **Al leer:** **fuzzing del parser** (semilla fija o guiado por cobertura), límites de tamaño e inyección (p. ej. XXE).<br>- **Al escribir:** límites de tamaño y memoria, neutralización de fórmulas en CSV/Excel e **ida y vuelta** (lo escrito se vuelve a leer igual). | - **Mutación** sobre el diff. |
| **SEG** | Autenticación, autorización, filtros, cifrado, enmascarado, CORS, secretos | - **Pruebas negativas** (otro perfil, sin token, token vencido).<br>- Revisión de seguridad.<br>- **Revisión adversarial** con dos revisores y juez. | - **Propiedades** (p. ej. el enmascarado nunca expone el dato completo).<br>- **Fuzzing** de headers y tokens. |
| **REF** | Refactor o subida de versión sin cambio de comportamiento | - **Caracterización** (snapshot/golden files) sobre lo tocado *antes* de modificarlo.<br>- Suite existente en verde (si una prueba cambia por la subida, se aprueba explícitamente).<br>- **Diferenciales** en reescrituras.<br>- Volver a correr el **fuzzing de API** existente si sube el framework web o la librería de serialización. | - **Mutación** sobre el código viejo *antes* del refactor para comprobar que la suite sirve como red. |
| **FIX** | Corrección de un bug | - **Prueba de regresión** que reproduce el bug (falla antes del arreglo y pasa después).<br>- Comprobar si el mismo patrón existe en código hermano y cubrirlo. | - **Propiedad** que generalice el caso del bug. |
| **PRU** | El cambio solo toca pruebas | - Suite en verde; pruebas derivadas de especificación o ADR (no de la implementación).<br>- **Mutación** del código bajo prueba (al menos en reglas y bordes críticos) para confirmar que cada grupo lógico de pruebas nuevas atrapa fallos. | - **Revisión adversarial de las pruebas:** comprobar que prueban el servicio y no solo el mock. |
| **UI** | Front: componentes, páginas, formularios, flujos, estado | - **Contrato** con backend o BFF (los campos que usa la pantalla existen en la respuesta).<br>- **Pruebas de componente** sobre lo nuevo en todos sus estados: **con datos, vacío, cargando y con error**.<br>- **Estado de error controlado:** ante fallo del backend (p. ej. `500`), muestra mensaje controlado sin detalle técnico ni stack trace.<br>- Verificación en DEV/QA (qué se ve en pantalla y qué se manda al backend). | - **E2E** de flujos críticos (contra backend simulado desde el contrato, incluyendo respuestas lentas o fuera de orden).<br>- **Accesibilidad automática** (`axe`).<br>- **Propiedades** sobre lógica pura (formatos, validaciones, cálculos).<br>- **Regresión visual** donde exista.<br>- **Tests autorreparables** solo para selectores/navegación, nunca aserciones. |
| **IA** | Funcionalidad con modelo, prompts, skills o subagentes | - **Evals** con rúbrica (10–20 casos versionados y muestra revisada a mano) ante cambios de comportamiento.<br>- **Red teaming** si lee contenido externo o tiene herramientas con efecto.<br>- **Diferenciales** al cambiar de modelo o de prompt. | - **Metamórficos.** |
| **CFG** | Infraestructura, K8s, CI, hooks, configuración por ambiente | - Verificación del diff efectivo y del impacto si se afloja un control; verificación posterior en el ambiente con monitoreo. | — |
| **TRV** | Solo texto visible, comentarios o docs que no instruyen a un agente | - No requiere pruebas nuevas (solo revisión humana del diff). | — |

---

## Catálogo de técnicas: cuándo SÍ y cuándo NO aplicar cada una

| Técnica | Qué comprueba | Cuándo SÍ aplica | Cuándo NO aplica |
| --- | --- | --- | --- |
| **Revisión adversarial con juez** | Agentes en contexto nuevo, con solo el brief, intentan romper el cambio (hasta 8 hallazgos cada uno). El juez descarta primero leyendo y reproduce con una prueba real los de gravedad alta y media. Puede ser la skill `pruebas-adversariales` en modo juez. | Cambios de **riesgo medio o alto** escritos por un agente (especialmente si el mismo modelo hizo código y pruebas). | Cambios triviales, riesgo bajo, prototipos desechables o cuando falta especificación o juez. |
| **Propiedades** | Una regla universal ejecutada con cientos de entradas generadas (semilla fija en PR; aleatoria en corridas programadas). | Ida y vuelta (cifrar/serializar), parsers y validaciones, cálculos con límites (dinero, fechas, rangos), idempotencia, conservación de saldos, refactors, lógica pura en front. | Código pegamento, interfaz visual o reglas forzadas donde un ejemplo concreto es más claro. |
| **Fuzzing de API / payload** | Cientos de entradas hostiles (basura pura + casi válidas) dentro del proceso; exige nunca responder `5xx`, formato de error consistente, sin trazas internas y respuesta rápida (< 2 s). Con un **arnés reutilizable** escrito una vez por repo: el agente solo declara la operación, una petición válida de base y la semilla. | Endpoint nuevo o que cambia lo que acepta, consumidor de mensajes o webhook nuevos, subida de framework web o serializador. | Endpoints sin cambios, lógica interna sin entrada externa, UI. **Nunca contra DEV, QA o PRO con integraciones reales.** |
| **Fuzzing guiado por cobertura** | Fuzzer que muta entradas según las ramas de código que va alcanzando. | Parsers y decodificadores propios de datos externos (XML/SOAP, CSV, Excel, tramas binarias), cifrado y enmascarado. | CRUD normal (ahí basta el fuzzing de API). |
| **Mutación (sobre el diff)** | Introduce fallos pequeños (`>=` → `>`, `+` → `-`, quitar llamada) para comprobar si las pruebas los detectan. **Con herramienta por omisión** (PIT en Java, StrykerJS en JS/TS), limitada a las clases del diff. A mano solo si el repo no la tiene, con un máximo de 10 mutantes críticos. Los mutantes vivos van **juntos** a un solo agente. | Lógica crítica (dinero, permisos, validaciones) ya probada, pruebas generadas por agente con cobertura alta, antes de una migración/refactor sobre código viejo. | Proyecto entero de una vez, código sin pruebas, pegamento, UI o SQL. |
| **Concurrencia** | N hilos/tareas sincronizados con barrera contra el **motor de base real** (p. ej. Testcontainers); criterio "exactamente uno gana". | Dos escrituras posibles sobre el mismo registro (saldos, intentos, estados), generación de IDs, crons que pueden encimarse. | Lectura pura. *(Con mocks o BD en memoria distinta no demuestra nada).* |
| **Caos y resiliencia** | Respuestas hostiles simuladas: timeout, corte, `200` con HTML/vacío/error interno, fallo tras efecto, duplicados, desorden. | Clientes hacia sistemas externos, consumidores de mensajes, llamadas del front al backend. | Código sin dependencias externas. |
| **Contrato** | Diff de compatibilidad (`openapi.yaml`, `.proto`, GraphQL, esquemas de ruta) o pruebas Pact dirigidas por el consumidor. | APIs o mensajes cuyos dos lados evolucionan por separado (incluye front ↔ BFF/backend). | Código interno de un solo servicio. |
| **Reglas de arquitectura** | Validación automática en el build de capas, dependencias y antipatrones recurrentes (p. ej. punto flotante para dinero). | Reglas permanentes del repo (corren en todo build con línea base para lo heredado). | Reglas que cambian caso por caso. |
| **Caracterización y diferenciales** | Guarda entradas/salidas actuales como red (golden files) o compara dos versiones corriendo en paralelo; en migraciones, conteos y sumas por llave. | Reescrituras, migraciones de datos, subidas de versión, refactors grandes, cambios de modelo o prompt. | Cuando no se pueden correr ambas versiones o no se busca equivalencia. |
| **Metamórficos** | Relaciones entre dos respuestas (p. ej. agregar un filtro nunca aumenta resultados; suma de filas = total; unión de páginas = total sin duplicados). | Búsquedas, reportes, paginación/orden, reglas antifraude, salidas de modelos. | Cuando existe una respuesta exacta conocida. |
| **Carga y volumen** | Comportamiento bajo tráfico con herramienta de volumen (k6, Gatling, JMeter, Locust) o presupuestos de rendimiento en front (bundle, Lighthouse). | Rutas de alto volumen, cambios en pools/hilos/índices/consultas calientes, pantallas con listas grandes. | Cambios sin impacto en rendimiento. *(Corre fuera del PR, antes de PRO).* |
| **Evals y LLM como juez** | 10–20 casos versionados comparando versión vieja vs. nueva con rúbrica y revisión humana de muestra. | Funciones con LLM; cambios de comportamiento en prompts, skills o subagentes. | Código tradicional. |
| **Red teaming** | Entradas diseñadas para inyectar instrucciones, exfiltrar datos o saltar reglas. | Agentes, skills o funciones con modelo que leen contenido externo (logs, tickets, webs) o ejecutan herramientas con efecto. | Sin modelo, o herramientas internas sin entrada externa. |
| **Pruebas de front** | Unitarias/propiedades sobre lógica pura, componentes (con datos, vacío, cargando, error), backend simulado desde contrato, E2E críticos, accesibilidad (`axe`) y regresión visual. | Todo cambio UI no trivial. | Cambios de texto o estilo sin lógica. |
| **Tests autorreparables** | Agente que actualiza localizadores/navegación en E2E tras cambios de interfaz. | Suites E2E rotas solo por cambio de selector. | Cuando la app está rota o cambió de comportamiento (**nunca** reparar aserciones ni valores esperados). |

---

## Cuándo corre cada prueba y excepciones

### Dónde y cuándo se ejecutan

| Momento | Qué pruebas corren |
| --- | --- |
| **Local (antes del PR) y en CI por PR** | Suite completa (unitarias + integración), pruebas adversariales y fuzzing de API con **semilla fija**, cobertura del diff, análisis estático, reglas de arquitectura y mutación sobre el diff. |
| **Programado (CI periódico)** | Propiedades con semilla aleatoria, exploración de fuzzing guiado con presupuesto de tiempo, mutación completa de módulos de dinero y caos extendido. Cada contraejemplo se guarda como caso fijo. |
| **Fuera del PR (antes de PRO)** | Pruebas de carga y volumen; `EXPLAIN` de consultas nuevas sobre tablas grandes en QA (solo lectura); verificación funcional en DEV y QA. |

### Consumo de tokens: reglas para los agentes

Lo caro de un agente es lo que lee. Estas reglas bajan el consumo sin quitar controles (plan, regla 16):

| Regla | Qué se hace |
| --- | --- |
| **Brief del cambio** | Quien conduce arma, después de verificar, un archivo de unas 300 líneas con la ficha y la especificación copiadas, el `--stat` y la ruta del diff (sin generados ni lockfiles), los ADR que tocan el código y los comandos de prueba. Se arma copiando y con comandos, no resumiendo. Es lo único que leen los subagentes, junto con [`reglas-revisor.md`](reglas-revisor.md). |
| **Nada de la guía completa** | Ningún subagente abre el plan ni esta guía. Del repo, solo los archivos del diff y lo que un hallazgo necesite. |
| **Salida filtrada** | Las pruebas corren en silencio y el agente lee solo las que fallan, con un máximo de 20 líneas cada una (comandos en el anexo D del plan). |
| **Topes** | 8 hallazgos por revisor con confianza de al menos 60 %; el juez reproduce solo los de gravedad alta y media; máximo 2 rondas de revisión (la tercera se escala). |
| **Un agente por tarea, no por elemento** | Un solo subagente a ciegas en riesgo alto (ejemplos, propiedades y fuzzing); un solo agente para todos los mutantes vivos; sin `security-reviewer` si la lente de seguridad ya revisó el mismo diff. |
| **Modelo por rol** | Correr pruebas, aplicar mutantes y filtrar salidas va en un modelo mediano. Los revisores, y el juez de los hallazgos de gravedad alta en riesgo alto, usan el más capaz. |
| **Medir** | En el piloto se registran los tokens por etapa y los hallazgos aceptados por cada 100 mil tokens de cada control. |

**No se recorta:** las pruebas derivadas de la especificación; el juez en los hallazgos graves; la concurrencia contra base real; las pruebas negativas de autorización; la idempotencia; ni los controles deterministas del build.

### Si el repo no puede correr una prueba obligatoria

Una prueba que el repo no tiene infraestructura para ejecutar (por ejemplo, concurrencia o constraints sin base real) **no se da por cumplida ni se sustituye por un mock que oculte el riesgo**:

- **Riesgo bajo o medio:** se registra como riesgo abierto en el PR con su razón y lo acepta quien revisa el PR.
- **Riesgo alto:** además requiere un **control compensatorio** (p. ej. prueba en QA con peticiones simultáneas reales, revisión adversarial con lente de concurrencia, conciliación post-despliegue o feature flag), un ticket de seguimiento para cerrar la brecha y firma de aprobación antes de PRO.

### Vía de urgencia (incidente abierto en PRO)

- **Se mantiene siempre:** la prueba que reproduce el fallo (o pasos reproducibles si no hay runner) + la suite del repo.
- **Se puede posponer (plazo máximo 2 días hábiles):** el resto de las pruebas de la ruta y la revisión adversarial, con ticket de seguimiento.

### Reglas que no se negocian

- Nunca borrar ni desactivar pruebas (`@Disabled`, `it.skip`, `t.Skip`, `@pytest.mark.skip`, `#[ignore]`), ni bajar umbrales o agregar exclusiones de cobertura para que el build pase.
- Nunca correr fuzzing contra DEV, QA o PRO con integraciones reales.
- Un hallazgo de revisión adversarial solo bloquea o se acepta cuando existe una prueba que lo reproduce (si el repo no tiene cómo reproducirlo, queda documentado como riesgo abierto).
