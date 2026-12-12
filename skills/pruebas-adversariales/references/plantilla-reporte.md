# Plantilla del reporte de pruebas adversariales

Va en `docs/pruebas-adversariales/<nombre>.md`. Las secciones vacías se omiten, salvo "Hallazgos": si no hay,
dice "Ninguna prueba falló".

````markdown
# Pruebas adversariales: <qué se prueba, en palabras>

| | |
| --- | --- |
| Fecha | AAAA-MM-DD |
| Rama | `<rama>` |
| Base | `origin/deploy_PRO` (`<sha corto>`) |
| Commits atacados | `<sha corto>` <asunto>; `<sha corto>` <asunto> |
| Jira | <CLAVE o "sin clave"> |
| Resultado | N pruebas: P pasan y K fallan (K bugs: x 🔴, y 🟡, z 🟢) |

## Qué cambió

De 2 a 5 líneas: qué hace el cambio y qué reglas promete.

## Cómo se atacó

| Superficie | Qué se buscó romper | Clase de prueba |
| --- | --- | --- |
| `ClaseAtacada` / vista / consumer | ataques en pocas palabras | `ClaseAtacadaAdversarialTest` |

## Hallazgos

Las pruebas de esta sección se quedan fallando a propósito hasta que se corrija el código.

### 1. <título corto del bug> 🔴

- **Prueba:** `src/test/java/.../ClaseAtacadaAdversarialTest.java:<línea>`, método `<metodo>`
- **Código:** `src/main/java/.../ClaseAtacada.java:<línea>`
- **Escenario:** la entrada o la secuencia, concreta.
- **Esperado:** la regla que debería cumplirse.
- **Obtenido:** el resultado o la excepción, con el mensaje de la aserción recortado.
- **Por qué importa:** a quién afecta y cómo (dinero, reporte que sale mal, mensaje perdido, datos personales).
- **Cómo reproducir:** `./gradlew test --tests '<paquete>.<Clase>.<metodo>'`

## Veredictos

Solo en modo juez. Una fila por hallazgo recibido, incluidos los rechazados (para que nadie los vuelva a
reportar). Va tal cual a la sección "Hallazgos de la revisión adversarial" del PR.

| # | Hallazgo | Lente | Gravedad | Veredicto | Prueba | Razón o salida |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | resumen en una línea | seguridad y datos | alta | Aceptado | `ClaseAdversarialTest.metodo` | mensaje de la aserción, recortado |
| 2 | resumen en una línea | corrección y bordes | media | Rechazado | — | validación previa en `Clase.java:<línea>` |
| 3 | resumen en una línea | corrección y bordes | baja | No reproducido: tope | — | — |

## Lo que resistió

Opcional. Una fila por regla, sin el detalle de cada prueba.

| Regla | Pruebas |
| --- | --- |
| la regla que se cumple | `Clase.metodo`, `Clase.otroMetodo` |

## Descartadas

| Lo que se intentó | Por qué no es bug |
| --- | --- |
| el ataque | la validación que lo frena antes, o el contrato que dice que así debe ser |

## Fallas previas de la suite

| Prueba | Detalle |
| --- | --- |
| `Clase.metodo` | falla también sin las pruebas nuevas |

## Fuera de alcance

- Lo que no se pudo probar en local (datos de PRO, otro servicio, carga) y cómo se probaría.

## Cómo correrlas

```bash
./gradlew test --tests '*Adversarial*'
```
````

## Ronda nueva sobre el mismo cambio

Si el reporte ya existe y es del mismo cambio, no se crea otro archivo. Se actualiza la tabla de arriba (fecha,
commits atacados y resultado acumulado) y se agrega al final:

```markdown
## Ronda N (AAAA-MM-DD)

Commits atacados en esta ronda: `<sha corto>` <asunto>.

### Hallazgos
### Lo que resistió
### Descartadas
```

Los hallazgos de rondas anteriores que ya se corrigieron se marcan en su sección con "Corregido en `<sha corto>`";
no se borran.
