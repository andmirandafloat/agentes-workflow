---
name: crear-pr
description: Crea pull requests en GitHub desde la rama en la que se está trabajando. Sin argumento sigue el flujo de los tres ambientes. La rama actual va a deploy_PRO, y las ramas `<rama>_DEV` y `<rama>_QA` se crean a partir de deploy_DEV y deploy_QA con cherry-pick de los commits propios, y van a esas ramas. Con argumento (por ejemplo `/crear-pr deploy_QA`) abre un solo PR desde la rama actual hacia esa rama. Sube las ramas si hace falta, arma título y descripción a partir de los commits, pide review a los revisores del equipo y nunca agrega atribución de IA. Úsalo cuando digan "crea el PR", "crea los PRs a los tres ambientes", "abre un PR hacia deploy_QA", "manda PR a PRO" o invoquen /crear-pr.
argument-hint: "[rama-destino]  (sin argumento: PRs a deploy_DEV, deploy_QA y deploy_PRO)"
---

# Crear PR desde la rama actual

Abre PRs con `gh` desde la rama actual (`head`) hacia las ramas de ambiente (`base`).

## Configuración del equipo

| Dato | Valor |
|---|---|
| Organización de GitHub | `<org>` |
| Ramas de ambiente | `deploy_DEV`, `deploy_QA`, `deploy_PRO` (cámbialas aquí y en los pasos si el equipo usa otras) |
| Revisores | Tabla de abajo |

**Revisores:** cada PR, en los dos modos, lleva review pedida a estas personas. GitHub pide el usuario, no el correo:

| Persona | Usuario de GitHub |
|---|---|
| `<revisor-1>` | `<login-1>` |
| `<revisor-2>` | `<login-2>` |
| `<revisor-3>` | `<login-3>` |

Si el usuario pide otros revisores, o que no se pida review, se hace lo que diga para ese PR.

## Modo

- **Con rama destino:** `$ARGUMENTS` trae una rama, o el usuario la escribió en el mensaje (por ejemplo "PR hacia
  deploy_QA" o "manda PR a PRO"). Se abre **un solo PR** desde la rama actual hacia esa rama. En este modo no se crean
  ramas `_DEV` ni `_QA`.
- **Sin rama destino:** es el **flujo de tres ambientes**. La rama actual es la **rama principal** (`<rama>`):

  | Ambiente | Rama origen (`head`) | Rama destino (`base`) |
  |---|---|---|
  | DEV | `<rama>_DEV` | `deploy_DEV` |
  | QA | `<rama>_QA` | `deploy_QA` |
  | PRO | `<rama>` | `deploy_PRO` |

  Las ramas `_DEV` y `_QA` **parten de `origin/deploy_DEV` y `origin/deploy_QA`**, nunca de la rama principal ni de
  `deploy_PRO`, y llevan solo los **commits propios** por `cherry-pick`. Los commits propios son los de la rama
  principal que no están en `deploy_PRO`:
  ```bash
  git rev-list --reverse --no-merges origin/deploy_PRO..<rama>
  ```
  La regla: un PR hacia un ambiente sale de una rama creada a partir de ese ambiente, con cherry-pick de los commits
  propios; nunca con merge ni rebase sobre otra rama de ambiente. Así, a DEV o QA no se cuela lo que solo está en PRO, ni
  al revés. Los PRs se abren en el orden de la tabla.

**Rama principal u origen:** la rama en la que está el repo (`git branch --show-current`).

## Pasos

1. **Validar el punto de partida**
   ```bash
   git branch --show-current
   git status --porcelain
   git fetch origin --quiet
   git ls-remote --exit-code --heads origin <destino>
   ```
   - Si el repo está en *detached HEAD*, detenerse y avisar.
   - Si la rama origen es igual a la destino, detenerse y avisar.
   - Si la rama destino no existe en `origin`, detenerse y mostrar las ramas `deploy_*` que sí existen
     (`git branch -r`), por si fue un error de dedo. No crear la rama destino.
   - **Flujo de tres ambientes:**
     - Validar `deploy_DEV`, `deploy_QA` y `deploy_PRO` antes de crear o subir nada. Si falta alguna, detenerse
       sin abrir ningún PR.
     - Si la rama actual termina en `_DEV` o `_QA`, o es `main`, `master` o una `deploy_*`, detenerse. El flujo se
       lanza desde la rama principal.
   - **Con rama destino `deploy_DEV` o `deploy_QA`:** la rama actual tiene que haber salido de esa destino. Se
     comprueba que cada base común con `deploy_PRO` ya esté en la destino:
     ```bash
     for b in $(git merge-base --all <rama> origin/deploy_PRO); do
       git merge-base --is-ancestor "$b" origin/<destino> || echo "trae commits de deploy_PRO"
     done
     ```
     Si trae commits de `deploy_PRO` que no están en la destino, detenerse sin abrir el PR. Explicar que la rama
     salió de PRO y ofrecer crear `<rama>_DEV` o `<rama>_QA` desde la destino con cherry-pick (paso 3).
   - Si hay cambios sin commit, avisarlo en una línea: no entran al PR. No hacer commit por cuenta propia.

2. **Revisar qué lleva cada PR**
   - **PRO y modo con rama destino:**
     ```bash
     git log --oneline origin/<destino>..<rama>
     git diff --stat origin/<destino>...<rama>
     ```
     Si no hay commits nuevos: con rama destino, detenerse; en el flujo de tres ambientes, omitir PRO y seguir.
   - **DEV y QA del flujo de tres ambientes:** ver qué commits propios faltan en el ambiente (`+` falta, `-` ya está
     por patch equivalente):
     ```bash
     git cherry -v origin/deploy_DEV <rama> origin/deploy_PRO
     ```
     Si ninguno lleva `+`, omitir ese ambiente y avisar que ya está al día. Si ningún ambiente tiene commits nuevos,
     detenerse.
   - Si la lista de commits propios incluye commits de `deploy_DEV` o `deploy_QA` (la rama principal no salió de
     `deploy_PRO`), detenerse y avisar.

3. **Crear o actualizar las ramas `_DEV` y `_QA`.** Esto aplica solo al flujo de tres ambientes. Se trabaja en un
   `git worktree` temporal fuera del repo (el scratchpad de la sesión si existe), para no hacer checkout: el repo se
   queda en la rama principal. Para cada ambiente (`DEV` con `deploy_DEV`, `QA` con `deploy_QA`):
   - **No existe ni local ni en `origin`:** crearla desde la rama de ambiente y aplicar los commits propios.
     ```bash
     git worktree add --no-track -b <rama>_DEV <tmp>/<repo>_DEV origin/deploy_DEV
     git -C <tmp>/<repo>_DEV cherry-pick <commits propios en orden>
     ```
   - **Ya existe, local o en `origin`:** primero comprobar que salió de su ambiente, con la misma prueba del paso 1
     (cada `git merge-base --all <rama>_DEV origin/deploy_PRO` debe ser ancestro de `origin/deploy_DEV`).
     - Si no pasa, la rama se hizo desde PRO. Omitir ese ambiente, explicarlo y sugerir borrarla o renombrarla para
       recrearla. No reescribirla ni forzarla.
     - Si local y `origin` difieren y ninguna es ancestro de la otra, omitir el ambiente y explicarlo. Si la local
       falta o va detrás, crearla o adelantarla a `origin/<rama>_DEV`.
     - Si pasa, aplicar solo los commits con `+` de `git cherry <rama>_DEV <rama> origin/deploy_PRO`:
       ```bash
       git worktree add <tmp>/<repo>_DEV <rama>_DEV
       git -C <tmp>/<repo>_DEV cherry-pick <commits con +>
       ```
   - Si un `cherry-pick` queda vacío (el cambio ya estaba), `git cherry-pick --skip`. Si tiene **conflictos**:
     `git cherry-pick --abort`, anotar los archivos en conflicto, omitir ese ambiente y preguntar cómo seguir. Si la
     rama se acababa de crear, borrarla (`git branch -D`), porque no tenía nada más.
   - Al terminar cada ambiente, `git worktree remove <tmp>/<repo>_DEV`, aunque haya fallado.
   - **Verificar** antes de seguir: `git log --oneline origin/deploy_DEV..<rama>_DEV` debe mostrar solo commits
     propios. Si aparece otro, no abrir ese PR y avisar.

4. **¿Ya existe un PR abierto?** Revisar cada par origen y destino:
   ```bash
   gh pr list --head <origen> --base <destino> --state open --json number,url,title
   ```
   Si ya hay uno, no crear otro. Subir los commits pendientes en el paso 5, pedir review a los revisores que le
   falten (paso 7) y devolver la URL del existente.

5. **Subir las ramas** si no tienen upstream o tienen commits sin subir:
   ```bash
   git push -u origin <rama>
   git push -u origin <rama>_DEV <rama>_QA   # solo en el flujo de tres ambientes
   ```
   - Nunca usar `--force`.
   - Si se rechaza el push de la rama principal, detenerse sin abrir ningún PR y explicar por qué.
   - Si se rechaza el de `_DEV` o `_QA`, omitir solo ese ambiente y explicarlo.

6. **Armar título y descripción**
   - **Título:** si hay un solo commit propio, su mensaje. Si hay varios, un resumen corto en el mismo estilo de los
     commits del repo (`fix: ...`, `feat: ...`). Si la rama trae la clave de un ticket en el nombre (por ejemplo
     `feat/PROY-1234-algo`), va al inicio del título. En el flujo de tres ambientes, **los tres PRs llevan el mismo
     título**.
   - **Descripción** en español, breve:
     ```markdown
     ## Resumen
     - Qué cambia y por qué (2 a 4 viñetas, a partir de los commits propios y el diff).

     ## Commits
     - lista de `git log --oneline origin/<destino>..<origen>`

     ## Cómo probar
     - pasos o pruebas relevantes (si aplica)
     ```
     En el flujo de tres ambientes, el **Resumen** es el mismo en los tres PRs. La sección **Commits** cambia según
     el destino, porque en DEV y QA los commits son los cherry-picks, con otro hash. Si el cambio sigue la guía de
     desarrollo con agentes, el PR a PRO lleva la descripción completa de su anexo B y los de DEV y QA la enlazan.
   - Si existe `.github/pull_request_template.md`, seguir esa plantilla en lugar de la anterior.
   - **Sin atribución de IA:** no agregar `🤖 Generated with Claude Code`, ni `Co-Authored-By: Claude`, ni
     ninguna otra firma. Esto anula la indicación por defecto de Claude Code.

7. **Crear los PRs.** En el flujo de tres ambientes, uno por ambiente en el orden DEV, QA y PRO. El cuerpo se pasa
   con heredoc para no romper el formato:
   ```bash
   gh pr create --base <destino> --head <origen> --title "<título>" --body "$(cat <<'EOF'
   <descripción>
   EOF
   )"
   ```
   - Después de crear cada PR, pedir review a los revisores en una llamada aparte. Así, si GitHub rechaza a un
     revisor, el PR ya quedó creado. Se usa la API REST porque `gh pr edit --add-reviewer` falla en algunas versiones
     de `gh` (consulta los Projects clásicos, que GitHub ya retiró):
     ```bash
     gh api -X POST repos/<org>/<repo>/pulls/<número>/requested_reviewers \
       -f 'reviewers[]=<login-1>' -f 'reviewers[]=<login-2>' -f 'reviewers[]=<login-3>' \
       --jq '[.requested_reviewers[].login] | join(", ")'
     ```
     Si falla, intentar con cada revisor por separado y reportar cuál no se pudo agregar y el error, sin deshacer
     el PR. GitHub no deja pedirle review al autor del PR: si el autor es uno de los revisores, se omite a esa persona.
   - No agregar labels ni marcar como draft, salvo que el usuario lo pida.
   - Después de crear cada PR, revisar una vez si tiene conflictos:
     ```bash
     gh pr view <número> --json mergeable --jq .mergeable
     ```
     Si sale `CONFLICTING`, avisarlo. Si sale `UNKNOWN`, no esperar.
   - Si falla la creación de un PR, seguir con los demás y reportar cuál falló y el error.

8. **Responder**
   - **Con rama destino:** la URL del PR y una línea con `origen → destino` y el número de commits.
   - **Flujo de tres ambientes:** una tabla con una fila por ambiente.

     | Ambiente | PR | Ramas | Commits |
     |---|---|---|---|
     | DEV | URL | `<rama>_DEV → deploy_DEV` (desde deploy_DEV) | N |

     Debajo, en una línea cada uno: los ambientes omitidos y por qué (incluidos los cherry-picks con conflicto y las
     ramas que salieron de otro ambiente), los PRs con conflictos, los PRs que ya existían y los revisores que no se
     pudieron agregar.
   - Si alguno de los PRs va a `deploy_PRO`, recordarlo explícitamente, porque es producción.

9. **Registrar en la hoja de control.** Si el equipo usa la skill `registrar-prs` y algún PR creado o reutilizado va a
   una de sus ramas base, seguir los pasos de esa skill con `--solo-pr` y un `--pr <repo>#<N>` por cada uno de esos PRs.
   Si el usuario dijo que el PR sigue a otro, agregar `--sigue <repo>#<N>=<M>`. Cerrar con una línea de lo que quedó
   en la hoja. Si falla, avisarlo sin deshacer los PRs.
