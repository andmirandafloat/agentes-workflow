---
name: pruebas-adversariales
description: >-
  Lee el diff de la rama actual contra origin/deploy_PRO e intenta romperlo con pruebas adversariales. Escribe
  solo pruebas en src/test/java y un reporte en docs/pruebas-adversariales/<nombre>.md, con un nombre alineado
  con lo que se prueba o con el cambio (por ejemplo tienda-sin-ceros-reportes.md). No corrige el código: las
  pruebas que muestran un bug se quedan fallando y quedan documentadas en el reporte. Hace commits locales sin
  trailers de IA, sin push y sin PR; si el pre-commit corre las pruebas y alguna se queda en rojo, no hace commit
  y lo avisa. Corre en una conversación nueva, nunca en la que escribió el cambio. Si el usuario nombra otra
  rama base (por ejemplo deploy_QA), compara contra esa. En modo juez (el usuario pasa un archivo de hallazgos de los revisores adversariales y, si hay, el brief del
  cambio) no busca ataques propios: reproduce con pruebas esos hallazgos y entrega la tabla de veredictos. Activar
  cuando el usuario diga "haz pruebas adversariales", "intenta romper mi código", "rompe mi rama", "pruebas
  adversariales del cambio", "tests adversariales de PROY-1234" o "juzga estos hallazgos". Para revisar un PR sin
  escribir pruebas se usa pr-reviewer.
---

# Pruebas adversariales de la rama actual

Versión para Antigravity. La de Claude Code está en `../SKILL.md`: si se cambia una, se cambia la otra. Se instala
como `SKILL.md` en `~/.gemini/config/skills/pruebas-adversariales/`, junto a la carpeta `references/`.

Una prueba funcional revisa que el código haga lo esperado con datos razonables. Una prueba adversarial hace de
atacante, de cliente mal implementado, de reloj desfasado, de dato migrado sucio o de mensaje repetido, y busca
romper una regla que el cambio promete.

En Windows, `run_command` corre en PowerShell: el wrapper es `.\gradlew.bat` o `.\mvnw.cmd`, y los archivos
temporales van en `$env:TEMP`, nunca dentro del repo.

## Reglas

- **Qué se escribe:** solo archivos nuevos o propios en `src/test/java/**` y el reporte
  `docs/pruebas-adversariales/<nombre>.md`. Nada en `src/main`, `src/test/resources`, `build.gradle`, `pom.xml`,
  configuración, ADR ni otros docs. No se agregan dependencias: se usa lo que el repo ya tiene.
- **No se corrige el código.** Una prueba que muestra un bug afirma el comportamiento correcto y se queda
  fallando. Tampoco se ajusta para que pase ni se marca `@Disabled`.
- **Una prueba que falla, falla por el bug:** compila, es determinista y falla en la aserción (o por la excepción
  que el contrato no permite). Nunca por Docker, red, puertos, tiempos ni por un error de la propia prueba.
- **Commits solo locales**, en la rama actual. Sin `git push`, sin abrir PR y sin `--no-verify`. Si el pre-commit
  corre el build o las pruebas y alguna prueba se queda fallando a propósito, no se hace commit (paso 8).
- **Sin atribución de IA:** ni `Co-Authored-By`, ni `Generated with`, ni mención de Gemini o Antigravity en
  commits ni en el reporte (regla de `GEMINI.md`).
- **`git add` por ruta**, solo de lo que esta skill escribió. Nunca `git add -A`, `git add .` ni `commit -a`: el
  working tree puede traer cambios del usuario.
- **Nada fuera de la laptop:** no se conecta a bases, clusters ni servicios de DEV, QA o PRO. Docker local sí, para
  Testcontainers.
- **Contexto mínimo:** no se lee la guía de desarrollo con agentes. Si hay brief del cambio, se empieza por él. La
  salida de pruebas se lee filtrada (paso 6), nunca el log completo.

## Modos

Los dos modos corren en una conversación nueva, que no vio cómo se escribió el cambio: quien escribe no se revisa
ni se juzga (reglas 2 y 3 de la guía y su sección 5.1). Antes del paso 1, si en esta conversación se escribió o se
editó código de producción del cambio, detenerse y pedir que se lance en una conversación nueva, con el brief del
cambio.

- **Independiente** (por omisión): pasos 1 a 9. Busca sus propios ataques.
- **Juez** (el usuario pasa un archivo de hallazgos y, si hay, el brief): es el juez de la revisión adversarial (etapa 7 de la guía).
  No busca ataques propios. Hace los pasos 1, 2, 5, 6, 7, 8 y 9. En el paso 3 solo lee el brief y lo que cita
  cada hallazgo. En lugar del paso 4, hace el paso 4J. Las reglas de esta skill siguen valiendo: no corrige el
  código y la prueba de un hallazgo aceptado se queda fallando.

## Paso 1: Rama, base y alcance

1. `git fetch origin --quiet` y `git branch --show-current`. Si la rama es `deploy_*`, `main`, `master` o
   `development`, detenerse y avisar.
2. Base:
   - La que nombró el usuario, si nombró una (acepta `deploy_QA` u `origin/deploy_QA`). En modo juez, el archivo
     de hallazgos y el brief no son una rama base.
   - Si la rama termina en `_DEV` o `_QA`: `origin/deploy_DEV` u `origin/deploy_QA`, porque esas ramas salen de su
     ambiente con cherry-pick de los commits propios (como en `crear-pr`).
   - Si no: `origin/deploy_PRO`. Si el repo no la tiene (`git ls-remote --exit-code --heads origin deploy_PRO`),
     la rama por defecto (`git symbolic-ref --short refs/remotes/origin/HEAD`), y decirlo.
3. Commits del cambio: `git log --oneline <base>..HEAD`. Si sale vacío, no hay nada que atacar: avisar y terminar.
   Si trae commits que no son del cambio (merges de otra rama de ambiente, decenas de commits ajenos), avisar y
   preguntar antes de seguir.
4. Diff en un archivo temporal, no en el repo, sin lockfiles ni generados. Si el brief ya trae la ruta del diff,
   se usa esa:
   ```powershell
   git diff --stat <base>...HEAD
   git diff <base>...HEAD --output="$env:TEMP\adversarial.diff" -- . ':(exclude,glob)**/build/**' ':(exclude,glob)**/generated/**' ':(exclude,glob)**/*.lock' ':(exclude,glob)**/package-lock.json'
   ```
5. `git status --porcelain`:
   - Cambios sin commit en `src/main` u otro código de producción: detenerse y preguntar, porque las pruebas
     correrían contra código que no está en la rama.
   - Lo demás (reportes de build, `*.stackdump`, archivos sueltos) no se toca ni se incluye; se lista en el
     resumen final.
   - Si hay pruebas `*Adversarial*` sin rastrear de una corrida anterior, decirlo y preguntar si se integran a esta
     corrida o se dejan fuera.
6. Clave de Jira: de la rama o de los commits (`[A-Z][A-Z0-9]+-[0-9]+`). Puede no haber.
7. Hook de pre-commit: la carpeta de `git config core.hooksPath` o, si no hay, la de `git rev-parse --git-path
   hooks`. Si tiene `pre-commit` (o lo instala Husky, lefthook o pre-commit), leerlo y anotar si corre el build o
   las pruebas (`gradlew build`, `check` o `test`, `mvnw verify` o `test`, `npm test`). Decide el paso 8.

## Paso 2: Nombre del reporte

El nombre dice qué se prueba o qué cambio se agrega, no la fecha ni la herramienta.

1. Partir del último segmento de la rama. Quitar la clave de Jira y el sufijo `_DEV` o `_QA`.
2. Comprobar contra el diff que ese texto describe el cambio. Si es genérico (`fix`, `cambios`, `wip`, `ajustes`,
   solo la clave) o habla de otra cosa, armarlo a partir del cambio: de 2 a 6 palabras en español que digan qué
   se prueba.
3. Normalizar: minúsculas, kebab-case, sin acentos (`ñ` pasa a `n`), solo `[a-z0-9-]`, hasta 60 caracteres, sin
   la palabra "adversarial" (ya la dice la carpeta).

| Rama | Reporte |
| --- | --- |
| `bugfix/PROY-3412/tienda-sin-ceros-reportes` | `tienda-sin-ceros-reportes.md` |
| `feature/PROY-3500-cierre-evento-sin-bono` | `cierre-evento-sin-bono.md` |
| `bugfix/PROY-3412/reconexion-suscripciones-pubsub_QA` | `reconexion-suscripciones-pubsub.md` |
| `feature/PROY-3600` (sin descripción) | del cambio, por ejemplo `tope-retiros-parciales.md` |

Si `docs/pruebas-adversariales/<nombre>.md` ya existe:
- Si es del mismo cambio (misma rama o clave), no se crea otro: se agrega una ronda nueva al final (ver la
  plantilla).
- Si es de otro cambio, el nombre se hace más específico (por ejemplo, con el componente); nunca se sobrescribe.

Las clases de prueba también se nombran por lo que atacan: `<ClaseAtacada>AdversarialTest` para las unitarias y,
para las de integración, el sufijo que ya use el repo (por ejemplo `<Clase>AdversarialDbTest`).

Decir en una línea el nombre elegido antes de escribir.

## Paso 3: Entender el cambio y lo que promete

- Si hay brief del cambio, leerlo primero: trae la especificación, los ADR que aplican y los comandos de prueba.
- Leer completos los archivos de producción cambiados, no solo los hunks. De ahí, **un salto**: quien los llama y a
  quién llaman directamente (controller, consumer de Pub/Sub, repositorio, SQL, vistas, configuración `*.yaml` o
  `*.properties`). Un segundo salto solo si el cambio toca dinero, SQL o autorización.
- Leer lo que fija el contrato, sin recorrer todo: `GEMINI.md`, `AGENTS.md` o `CLAUDE.md` del repo, los ADR de
  `docs/ADR` que mencionan las clases o el tema del cambio (buscarlos con `Select-String -List`, no leerlos todos),
  Javadoc, Bean Validation y OpenAPI de la ruta tocada.
- Para el estilo de las pruebas, leer **una** prueba existente del área y los soportes compartidos (por ejemplo
  la anotación de pruebas de base del repo, las clases de `support/` y el arnés adversarial, si el repo tiene uno): nombres, idioma de los
  métodos, anotaciones, JUnit, Mockito, AssertJ y Testcontainers.
- Build: `gradlew` es Gradle y `mvnw` es Maven. Docker: `docker info`; si no corre, solo pruebas unitarias, y
  decirlo en el reporte.
- Anotar (en el plan de la tarea, no en el repo) la lista de reglas que el cambio promete ("siempre se cumple
  que…"). Esos son los blancos.

## Paso 4: Plan de ataque

Por cada regla, buscar cómo romperla. Solo se ataca lo que el cambio toca y sus contratos directos; el código que
no cambió entra solo si el cambio lo vuelve alcanzable. De la tabla se eligen las **2 o 3 categorías** que el diff
hace alcanzables, no todas.

| Categoría | Qué probar |
| --- | --- |
| Excepciones sin control | `null`, vacío, blancos, colección vacía, `Optional` vacío, enum desconocido, donde el contrato promete un valor, un error controlado o un 4xx |
| Entradas hostiles y bordes | ceros a la izquierda, espacios, mayúsculas, Unicode (acentos, NBSP, emojis, dígitos no ASCII), longitud máxima + 1, negativos, desbordes, escala de `BigDecimal`, `%`, `_` y `'` en SQL o `LIKE` |
| Tiempo | `America/Mexico_City` contra UTC, medianoche, fin de mes y de año, rangos inclusivos o exclusivos, con un `Clock` fijo |
| Fronteras que no coinciden | dos caminos del mismo dato que normalizan distinto (Java y SQL, crear y consultar, consumer y endpoint), un DTO o mensaje que quien lo consume no acepta |
| Estado y concurrencia | mensaje repetido o fuera de orden, reintento, idempotencia, fallo a medias dentro o fuera de la transacción, dos escrituras que se cruzan |
| Datos que ya existen | filas viejas o migradas con el formato anterior, nulos históricos, duplicados, datos que el cambio no regulariza |
| Seguridad | datos personales en logs, SQL armado con texto del usuario, autorización que se salta |

Primero lo que mueve dinero, datos que ve negocio o seguridad; después la robustez. Calidad antes que cantidad:
lo normal son de 5 a 15 pruebas. Más solo si el cambio mueve dinero o toca autorización, y diciendo por qué.

## Paso 4J: Plan del juez (solo en modo juez)

1. Leer el archivo de hallazgos. Unir los que tienen la misma causa.
2. **Primero leer y después probar.** Rechazar sin escribir una prueba lo que una validación previa frena o lo que
   contradice un contrato escrito (OpenAPI, Javadoc, ADR), citando la línea.
3. La gravedad la pone el revisor, pero el juez la revisa antes de aplicar el tope: sube a media o alta un
   hallazgo de gravedad baja si lo que describe mueve dinero, deja datos incorrectos que llegan a negocio, toca
   seguridad o puede tumbar el servicio, y lo dice en el reporte. Solo la sube; no la baja para ahorrarse una
   prueba.
4. Escribir la prueba mínima solo de los hallazgos de gravedad alta o media que queden. Los que siguen en
   gravedad baja quedan como "no reproducido: tope", salvo que toquen dinero o autorización.
5. Un hallazgo sobre una prueba débil ("solo prueba el mock") se reproduce con una mutación del código que esa
   prueba no detecta, en una copia desechable (`git worktree`), nunca en la rama.
6. Veredicto por hallazgo, en el reporte (plantilla, sección "Veredictos"):
   - **Aceptado:** la prueba falla por la razón del hallazgo.
   - **Rechazado**, con una de cuatro razones: la prueba pasa; una validación previa rechaza la entrada;
     contradice el contrato documentado; es lo que pide la especificación.
   - **No reproducido:** el repo no tiene cómo (por ejemplo, una carrera sin base real), o por otra causa, diciendo
     qué faltó.
   - **Hueco de la especificación.**

## Paso 5: Escribir las pruebas

- En `src/test/java`, en el mismo paquete que la clase atacada.
- Una prueba por ataque. Métodos en camelCase, en el idioma que ya use el repo, que digan el escenario y la regla
  (`storeWithLeadingZerosMatchesTheSameStoreWithout`).
- Javadoc en la clase: qué ataca y qué reglas deben cumplirse. En cada prueba, el nombre y el mensaje de la
  aserción dicen el escenario y la regla; Javadoc de método solo si con eso no alcanza.
- Si el repo tiene arnés adversarial (generador de entradas hostiles, fuzzer de endpoints), se usa; no se escribe
  otro.
- Se afirma lo correcto, no lo que pasa hoy. El mensaje de la aserción dice la regla rota.
- Deterministas: semilla fija (`new SplittableRandom(0xAD7E5A11L)`), `Clock` fijo, sin `Thread.sleep` para
  sincronizar (usar `CountDownLatch` o `CyclicBarrier`), sin depender del orden de las pruebas ni de datos de otra.
- Sin código repetido, para que Codacy no lo marque: constantes, helpers privados, `@ParameterizedTest` con
  `@ValueSource`, `@CsvSource` o `@MethodSource` en lugar de métodos copiados, y los soportes que ya tiene el repo.
- Las de base de datos usan la anotación y el contenedor que ya usa el repo, con los datos dentro de la prueba
  (no se escribe en `src/test/resources`).

## Paso 6: Correr y clasificar

Solo las clases nuevas, en silencio. Antes de cada corrida se borran los XML de la anterior: surefire no los borra,
y una falla vieja se leería como nueva.

```powershell
Remove-Item -Recurse -Force build\test-results\test -ErrorAction SilentlyContinue   # Gradle
.\gradlew.bat test --tests '<paquete>.<Clase1>' --tests '<paquete>.<Clase2>' -q --console=plain 2>&1 | Select-Object -Last 30
Remove-Item -Recurse -Force target\surefire-reports -ErrorAction SilentlyContinue   # Maven
.\mvnw.cmd -B -q test "-Dtest=<Clase1>,<Clase2>" "-Dsurefire.failIfNoSpecifiedTests=false" 2>&1 | Select-Object -Last 30
```

El veredicto es `$LASTEXITCODE` de esa corrida, no lo que se recorta. Después se lee en los XML solo lo que falla,
nunca el log completo: primero el total, porque `Select-Object -First 10` corta sin avisar, y si hay más se leen
por clase.

```powershell
$R = 'build\test-results\test'   # Gradle; en Maven, 'target\surefire-reports'
(Select-String -Path "$R\*.xml" -Pattern '<(failure|error)[ >]' -AllMatches | ForEach-Object { $_.Matches.Count } | Measure-Object -Sum).Sum   # total de fallas
Select-String -Path "$R\*.xml" -Pattern '<(failure|error)[ >]' -Context 0,20 -ErrorAction SilentlyContinue | Select-Object -First 10
```

Si el build encadena una verificación de cobertura a `test` (por ejemplo `jacocoTestCoverageVerification`),
con un subconjunto puede fallar por cobertura: excluirla (`-x jacocoTestCoverageVerification`) o ignorar esa falla.

Cada prueba que falla cae en uno de tres casos:

1. **Bug real: se queda fallando.** Antes de darla por buena:
   - si usa hilos, tiempo real, Testcontainers o red local, corre dos veces y falla igual; si es determinista
     (semilla y `Clock` fijos, sin hilos), basta una corrida;
   - la entrada puede llegar de verdad: no la frena una validación anterior (Bean Validation, el consumer, el BFF,
     una restricción de la tabla);
   - ningún contrato del repo (ADR, Javadoc, runbook) dice que ese es el comportamiento esperado;
   - se ubicó la línea de `src/main` que lo causa.
2. **La prueba está mal** (supuesto falso, entrada imposible, contradice un contrato escrito): se corrige para que
   afirme el contrato real o se borra, y va a "Descartadas" del reporte.
3. **Infraestructura** (Docker, puerto, timeout): se arregla el entorno o se quita la prueba. Nunca se queda
   fallando por eso.

Un error de compilación nunca se queda: tumbaría toda la suite.

Cada prueba tiene **dos intentos** de ajuste (casos 2 y 3). Si al tercero sigue sin fallar por la razón correcta, se
borra y va a "Descartadas" con lo que faltó.

Al final, la suite completa una vez, en silencio y borrando antes los XML (`.\gradlew.bat test -q --console=plain`
o `.\mvnw.cmd -B -q test`), y se leen solo el código de salida y las fallas de los XML. Solo deben fallar las de bug real. Si falla otra prueba,
correrla sola: si falla igual, es una falla previa y se anota en el reporte sin tocarla; si solo falla junto con las
nuevas, una prueba nueva deja estado compartido y se corrige.

## Paso 7: Reporte

Escribir `docs/pruebas-adversariales/<nombre>.md` con la [plantilla](references/plantilla-reporte.md), en español,
sin nombres de personas. Severidad: 🔴 dinero, datos incorrectos que llegan a negocio, seguridad o caída; 🟡 borde
real con impacto acotado o poco probable; 🟢 robustez sin impacto visible. Corto: "Lo que resistió" va en una tabla
de reglas, sin repetir el detalle de cada prueba, y "Descartadas" en una línea por ataque. En modo juez, el reporte
lleva la sección "Veredictos" con la tabla de todos los hallazgos recibidos, que es la que va al PR.

## Paso 8: Commits locales

**Sin commit si el hook corre las pruebas.** Si el pre-commit corre el build o las pruebas (paso 1) y al menos una
prueba se queda fallando a propósito, no se hace ningún commit, ni de las pruebas ni del reporte: el hook las
correría y rechazaría el commit, y `--no-verify` no se usa. Las pruebas y el reporte se quedan en el working tree,
sin `git add`, y el resumen lo dice (paso 9). Si no quedó ninguna en rojo, se sigue con los commits.

Seguir el estilo de mensajes del repo (`git log -10 --format=%s`). Dos commits: pruebas y reporte.

```powershell
git add -- <ruta de cada prueba nueva>
git commit -m "test: pruebas adversariales de <tema> (<CLAVE>)" -m "<N> pruebas; <K> fallan a propósito porque muestran bugs. Ver docs/pruebas-adversariales/<nombre>.md."
git add -- docs/pruebas-adversariales/<nombre>.md
git commit -m "docs: reporte de pruebas adversariales de <tema> (<CLAVE>)"
```

Sin clave de Jira, el mensaje va sin el paréntesis. Si un hook de formato o lint (Spotless, Checkstyle) rechaza el
commit, se corrige el formato solo en los archivos de esta skill; si pide tocar otros archivos, detenerse y avisar.
Si lo rechaza porque fallan el build o las pruebas, no se toca ninguna prueba para que pase: se quita del índice lo
que esta skill agregó (`git restore --staged -- <rutas>`), se deja en el working tree y se avisa, como arriba.

Verificar:

```powershell
git log -2 --format='%h %s%n%b'   # sin Co-Authored-By ni firmas
git status -sb                    # "ahead N" y solo los cambios que ya había antes
```

## Paso 9: Resumen al usuario

- Veredicto en una línea: "N pruebas, K fallan: K bugs (x 🔴, y 🟡, z 🟢)", o "no encontré bugs" sin rellenar. En
  modo juez: "H hallazgos: A aceptados, R rechazados, N no reproducidos, E huecos de especificación", y la tabla de
  veredictos.
- Cada bug con la prueba (`ruta:línea`), la línea de `src/main` que lo causa y el escenario en una oración.
- Ruta del reporte y hashes de los commits. Si no hubo commit por el hook, las rutas que quedaron sin commit y que
  decide quien conduce: hacer commit junto con la corrección de los bugs, o saltarse el hook con su permiso.
- Avisos: si se sube la rama así, `test` falla en el pipeline por las pruebas en rojo; archivos que ya estaban sin
  commit y no se tocaron; fallas previas de la suite.
- Preguntar si se corrige algún bug, como un cambio aparte. Esta skill no lo corrige.
