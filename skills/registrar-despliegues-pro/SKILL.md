---
name: registrar-despliegues-pro
description: >-
  Registra en la hoja de Google Sheets de despliegues a producción una fila por cada PR tuyo que ya llegó a
  producción en los repos de la hoja (una pestaña por repo).
  El despliegue sale de los Deployments exitosos de GitHub del ambiente Production (deploy.yml de imagen o
  setup-k8s de manifiestos), no del merge a deploy_PRO. No duplica: salta los PRs que ya tienen fila.
  Úsalo después de desplegar a PRO o cuando digan "registra el despliegue", "ya se desplegó a PRO, anótalo",
  "agrega el despliegue a la hoja", "actualiza la hoja de despliegues" o invoquen /registrar-despliegues-pro.
  Para ver qué falta desplegar es pendientes-pro; esta skill no despliega ni mergea nada.
argument-hint: "[desde AAAA-MM-DD] [repo o pestaña ...] [prueba]  (sin argumentos: todo lo tuyo desde DESDE_DEFAULT)"
---

# Registrar despliegues a PRO en la hoja

## Configuración del equipo

En el bloque "Configuración del equipo" al inicio de `registrar_despliegues_pro.py`:

| Constante | Qué lleva |
|---|---|
| `SPREADSHEET_ID` | El id de la hoja de despliegues (`https://docs.google.com/spreadsheets/d/<id>/edit`) |
| `OWNER` | La organización de GitHub dueña de los repos |
| `PESTANAS` | Repo de GitHub → nombre de su pestaña en la hoja, una por repo |
| `DESDE_DEFAULT` | El día desde el que se llena la hoja |

Columnas, con una fila por PR tuyo desplegado:

| Columna | Qué lleva |
|---|---|
| Fecha propuesta | Merge del PR a `deploy_PRO`, en hora CDMX (`AAAA-MM-DD HH:MM`) |
| Fecha aplicada | Despliegue exitoso a Production que llevó el PR, en hora CDMX |
| Autor | Tu nombre de GitHub (`gh api user` → `name`) |
| Rama a integrar | La rama del PR (`headRefName`) |
| Descripción | Título del PR |
| Notas | `PR #N <url> · deploy de imagen\|manifiestos <sha> (<workflow>) · run <url>` y, si aplica, cuándo se aplicaron sus manifiestos o que el run terminó en `failure` aunque el deploy salió bien |

`PR #N` en *Notas* es la llave para no duplicar. No hay que quitarlo si se edita la fila a mano.

## Cómo decide qué se desplegó

`registrar_despliegues_pro.py`, en el directorio de esta skill, importa `pendientes_pro.py` de la skill
`pendientes-pro` y usa la misma lógica: `despliegues_exitosos`, `compare`, `detalle_prs`, `clasificar` y
`pr_es_mio`. Por eso las dos carpetas tienen que estar juntas, en el mismo directorio de skills.

1. Lista los Deployments exitosos de `Production` (los últimos 50) y separa los de **imagen**
   (`deploy*.yml` o `release*.yml`) de los de **manifiestos** (`setup-k8s.yml`).
2. Por cada despliegue desde `--desde`, compara su commit contra el despliegue anterior del mismo tipo y saca
   los PRs a `deploy_PRO` que entraron ahí. Se salta los redeploys del mismo commit y avisa de los rollbacks.
3. A cada PR le asigna el despliegue que lo llevó a PRO:
   - Con código: el primer deploy de imagen que lo trae.
   - Solo con `kubernetes/` de PRO: el primer `setup-k8s`.
   - Solo con CI, docs o pruebas: no se registra, porque no cambia nada en PRO. Sale en `sin_efecto`.
4. Se queda con los tuyos, es decir, los PRs donde eres autor del PR o de algún commit. Los de otros que
   salieron en los mismos despliegues van en `de_otros`, solo para el reporte.
5. Descarta los que ya están en la pestaña, según el archivo `--registrados`.

## Pasos

1. **Argumentos**, tomados de `$ARGUMENTS` o del mensaje:
   - Una fecha → `--desde AAAA-MM-DD`. Por defecto es `DESDE_DEFAULT`.
   - Nombres de repo o de pestaña → `--repo <nombre>` por cada uno.
   - "prueba", "sin escribir" o "nada más dime" → hacer todo menos el paso 4.

2. **Leer lo que ya tiene la hoja**, con `mcp__claude_ai_Google_Sheets__get_values` para cada pestaña, en el
   rango `'<pestaña>'!A2:F2000`. Guardar las respuestas en el scratchpad como un JSON
   `{"<pestaña 1>": [[...], ...], "<pestaña 2>": [...], ...}` (todas las de `PESTANAS`), con los `values` de cada una
   (`[]` si viene vacía). Sin este archivo no se puede descartar lo que ya está registrado. No te saltes este paso.

3. **Correr el script** con Bash y `timeout` de 300000. Tarda unos 20 s.
   ```bash
   python "<directorio-de-la-skill>/registrar_despliegues_pro.py" --registrados "<scratchpad>/registrados.json" [--desde AAAA-MM-DD] [--repo X]
   ```
   Imprime JSON: `repos[]` con `pestana`, `filas` (las que hay que agregar, en orden de despliegue),
   `ya_registrados`, `sin_efecto`, `de_otros`, `avisos` y `error`. Si `gh` no tiene sesión, sugerir
   `! gh auth login`.

4. **Agregar las filas**, con `mcp__claude_ai_Google_Sheets__append_values` por cada pestaña que tenga
   `filas`: `spreadsheetId` del JSON, `range` `'<pestaña>'!A1` y `values` = `filas` tal cual. Una sola
   llamada por pestaña. Después, releer la pestaña para confirmar que las filas quedaron.

5. **Responder** en una línea primero, por ejemplo "Registré 2 despliegues tuyos: 1 en Pedidos y 1 en BFF".
   Luego:
   - Una tabla con lo agregado: pestaña, PR, título, fecha aplicada.
   - Una línea por pestaña con lo que ya estaba registrado o no tuvo efecto en PRO, si hay.
   - Los avisos ⚠️, por ejemplo un rollback, un deploy sin anterior con qué comparar o un repo que no se pudo
     leer.
   - Si no hubo nada nuevo, decirlo y dar cuántos despliegues revisó por repo.
   - Los cambios de otros que se fueron en los mismos despliegues van en una sola línea al final, solo si
     hay, como contexto.

## Reglas

- **Solo agrega filas.** No borra, reordena ni edita filas existentes, aunque se vean mal. Si algo está mal,
  se le dice al usuario.
- No registrar PRs de otros, aunque se hayan ido en el mismo despliegue.
- No despliega, mergea ni lanza workflows. Para saber qué falta desplegar es `pendientes-pro`.
- La fuente es lo que registró GitHub. No ve cambios aplicados a mano con `kubectl`.

## Limitaciones conocidas

- Solo ve los últimos 50 Deployments de Production por repo y hasta 500 commits por comparación. El
  despliegue más viejo de esos 50 no tiene contra qué compararse y sale en `avisos`.
- Los commits directos a `deploy_PRO` sin PR no se registran, porque no hay PR con rama ni título.
- Si un PR trae código y manifiestos y se desplegaron en momentos distintos, la fila usa el deploy de imagen
  y *Notas* dice cuándo se aplicaron los manifiestos.
- Si la hoja suma una pestaña nueva, hay que agregarla en `PESTANAS` del script; el script no la descubre sola.
