---
name: actualizar-ramas-ambientes
description: Actualiza las ramas locales de ambiente deploy_DEV, deploy_QA y deploy_PRO del repo actual con lo que hay en origin, sin cambiar de rama. Solo avanza ramas (fast-forward). Si una rama local no existe la crea siguiendo a origin, y si tiene commits que no están en origin no la toca y pregunta qué hacer. Con argumento (por ejemplo `/actualizar-ramas-ambientes QA PRO`) actualiza solo esas. Úsalo cuando digan "actualiza las ramas de ambiente", "baja lo último de deploy_QA", "pon al día deploy_PRO", "actualiza mis ramas deploy" o invoquen /actualizar-ramas-ambientes.
argument-hint: "[DEV] [QA] [PRO]  (sin argumento: las tres)"
---

# Actualizar las ramas locales de ambiente

Pone las ramas locales `deploy_DEV`, `deploy_QA` y `deploy_PRO` del repo actual en el mismo commit que
`origin/<rama>`. Todo lo hace `actualizar-ramas.sh`, que está en el directorio base de esta skill.

## Reglas

- **Solo avanza ramas.** Nunca hace `reset --hard`, `rebase`, `push` ni borra commits locales sin que el
  usuario lo confirme (ver el paso 3).
- **No cambia de rama.** Las ramas que no son la actual se mueven con `git update-ref`. La rama actual se
  avanza con `git merge --ff-only`, que también actualiza el working tree; si algún cambio sin commitear se
  pisaría, git se niega y el cambio queda intacto.
- Los archivos sin seguimiento (por ejemplo `.env`) no se tocan.

## Pasos

1. **Elegir las ramas.** `$ARGUMENTS` puede traer `DEV`, `QA`, `PRO` o el nombre completo (`deploy_QA`),
   en mayúsculas o minúsculas. Sin argumento son las tres.

2. **Correr el script** desde la raíz del repo, con la herramienta Bash:
   ```bash
   bash "<directorio-base-de-la-skill>/actualizar-ramas.sh" [DEV] [QA] [PRO]
   ```
   Con `--dry-run` muestra lo que haría sin cambiar nada; usarlo si el usuario pide ver antes.

   El script hace `git fetch origin --prune` y escribe una línea por rama:

   | Estado | Qué pasó |
   |---|---|
   | `AL_DIA` | La rama local ya estaba en el commit de origin. |
   | `AVANZADA` | Se movió al commit de origin (dice de qué commit a cuál y cuántos commits). |
   | `CREADA` | No existía en local; se creó siguiendo a `origin/<rama>`. |
   | `ADELANTE` | Tiene commits locales que no están en origin. No se tocó; lista esos commits. |
   | `DIVERGE` | Tiene commits locales y además le faltan commits de origin. No se tocó. |
   | `OMITIDA` | No existe en origin, o está abierta en otro worktree. |
   | `FALLÓ` | Era la rama actual y git no pudo avanzarla por cambios sin commitear. Termina con código 1. |

3. **Atender lo que no se pudo actualizar.**
   - `ADELANTE` o `DIVERGE`: mostrar los commits locales y preguntar. No decidir solo. Opciones:
     - Dejarla como está (opción por defecto).
     - Respaldarla y ponerla igual que origin. Solo con confirmación explícita:
       ```bash
       git branch <rama>_respaldo_<DD_MM_AAAA> <rama>
       git branch -f <rama> origin/<rama>   # si es la rama actual: git reset --hard origin/<rama>
       ```
       El nombre del respaldo sigue el que ya se usa en los repos (por ejemplo `deploy_QA_respaldo_12_08_2026`).
       Si es la rama actual y hay cambios sin commitear, avisar antes: `reset --hard` los borraría.
   - `FALLÓ`: decir qué archivos chocan y sugerir commitearlos o guardarlos con `git stash` antes de volver a
     correr la skill. No hacer el stash sin que el usuario lo pida.
   - `OMITIDA` por worktree: decir en qué worktree está abierta (`git worktree list`).

4. **Responder** empezando por el resultado en una línea (por ejemplo "deploy_DEV y deploy_QA quedaron al
   día con origin; deploy_PRO ya lo estaba"). Después, una línea por rama con los commits que avanzó, y lo
   que quedó pendiente con la pregunta del paso 3.
