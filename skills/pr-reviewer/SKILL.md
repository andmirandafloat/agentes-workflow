---
name: pr-reviewer
description: >-
  Hace code review de un Pull Request de GitHub (por número, URL o el PR de la rama actual) con `gh`:
  baja el detalle, el diff y los comentarios existentes, manda un subagente revisor a buscar bugs,
  problemas de seguridad, rendimiento, buenas prácticas y pruebas faltantes, entrega el resultado
  agrupado por severidad (🔴 Crítico, 🟡 Mejora, 🟢 Nitpick) y, solo si el usuario lo pide o lo
  confirma, publica el review en el PR. Úsalo cuando digan "revisa el PR 123", "haz review de este PR",
  "revisa mi rama antes del PR", "publica el review" o invoquen /pr-reviewer.
argument-hint: "[número o URL del PR] [rama-base]  (sin argumentos: el PR abierto de la rama actual)"
---

# Revisor de Pull Requests (GitHub vía `gh`)

Usa `gh` (ya autenticado). Todo es de solo lectura hasta el paso 5: no hacer checkout, commits ni cambios en el working
tree del usuario.

Es una segunda lectura de IA para el PR. No sustituye la revisión adversarial con juez de la guía de desarrollo con
agentes (sección 5.1): aquí el revisor opina y la verificación es la del paso 4, no una prueba que reproduce cada
hallazgo.

- **Organización por defecto:** `<org>`.
- **Repositorio:** el del directorio actual (`gh repo view --json nameWithOwner -q .nameWithOwner`),
  salvo que el usuario pase una URL de PR de otro repo; en ese caso usar `--repo <org>/<repo>` en
  todos los comandos de `gh`.
- **Argumentos:** `$ARGUMENTS` → primer valor = número o URL del PR; segundo (opcional) = rama base
  para revisar una rama que todavía no tiene PR.

## Paso 1: Ubicar el PR

1. Si viene número o URL, usarlo.
2. Si no, buscar el PR abierto de la rama actual:
   ```bash
   gh pr list --head "$(git branch --show-current)" --state open --json number,url,baseRefName
   ```
3. Si no hay PR, revisar la rama local contra su base: la rama del segundo argumento; si no se pasó,
   `origin/development` si existe (`git ls-remote --exit-code --heads origin development`); si no, la
   rama por defecto del repo (`gh repo view --json defaultBranchRef -q .defaultBranchRef.name`).
   Decir en una línea contra qué rama se comparó. En este modo no hay nada que publicar; al final
   ofrecer abrir el PR con `/crear-pr`.

## Paso 2: Obtener los cambios y el contexto

Guardar todo en el scratchpad de la sesión (`<scratch>`), no en el repo.

**Con PR:**
```bash
gh pr view <pr> --json number,title,body,author,baseRefName,headRefName,headRefOid,url,state,isDraft,additions,deletions,changedFiles,files
gh pr diff <pr> > <scratch>/pr-<n>.diff
git fetch origin "refs/pull/<n>/head" --quiet      # para leer archivos completos en la versión del PR
```
Comentarios existentes, para no repetir observaciones ya hechas:
```bash
gh pr view <pr> --json comments,reviews
gh api "repos/<org>/<repo>/pulls/<n>/comments" --paginate \
  --jq '.[] | {path, line, user: .user.login, body}'
```

**Sin PR (rama local):**
```bash
git fetch origin --quiet
git log --oneline origin/<base>..HEAD
git diff origin/<base>...HEAD > <scratch>/rama.diff
```

Los archivos completos en la versión revisada se leen con `git show <headRefOid>:<ruta>` (con PR) o
directo del working tree (sin PR). No hacer `gh pr checkout`.

Si el PR está cerrado o mergeado, avisarlo y preguntar si de todos modos se revisa.

## Paso 3: Análisis con subagente revisor

Lanzar un subagente con la herramienta `Agent` (`subagent_type: "general-purpose"`, descripción
"Review del PR <n>"). Si el diff pasa de ~1500 líneas cambiadas, partirlo por área (por ejemplo
dominio/servicios, infraestructura/adaptadores, pruebas) y lanzar hasta 3 subagentes en paralelo en
un solo mensaje.

El prompt del subagente debe llevar, porque no ve esta conversación:
- Título, descripción, rama base y head del PR, y `headRefOid`.
- Ruta del archivo de diff en el scratchpad y la lista de archivos cambiados.
- Cómo leer archivos completos (`git show <headRefOid>:<ruta>`) para revisar con contexto y no solo
  las líneas del diff. Que también lea el `AGENTS.md` o `CLAUDE.md` del repo y los ADR de `docs/` si existen.
- Los comentarios ya hechos en el PR, para no repetirlos.
- Que es de solo lectura: no editar archivos, no hacer checkout ni commits.
- Los criterios:
  - 🔴 **Bugs y lógica:** nulos, errores de concurrencia (hilos, pools, tareas asíncronas), casos borde no
    manejados, manejo incorrecto de transacciones o eventos, cambios de contrato (DTOs, respuestas HTTP, mensajes)
    que rompan a quien consume.
  - 🔒 **Seguridad:** datos sensibles o personales en logs, falta de validación de entrada,
    credenciales o URLs internas hardcodeadas.
  - ⚡ **Rendimiento y buenas prácticas:** consultas redundantes o N+1, código duplicado, violaciones
    de la arquitectura del proyecto o de SOLID.
  - 🧪 **Pruebas unitarias:** que cada cambio de lógica tenga su prueba, con las convenciones del repo (por omisión,
    nombres de prueba en camelCase y generadores y datos comunes reutilizados para no repetir código).
- El formato de salida: por hallazgo, severidad (🔴 Crítico / 🟡 Mejora / 🟢 Nitpick), `ruta:línea`
  (línea en la versión del PR), descripción en una oración, escenario concreto en el que falla, y
  bloque de código sugerido cuando aplique. Pedir que no infle la lista: sin hallazgos especulativos
  ni de estilo que ya cubra el formateador del repo.

## Paso 4: Verificar y entregar

1. Antes de mostrar nada, comprobar cada 🔴 leyendo el código citado. Descartar o bajar de severidad
   lo que no se sostenga; no pasar hallazgos sin verificar como críticos.
2. Mostrar al usuario, en español y empezando por el veredicto en una línea (por ejemplo "2 críticos,
   3 mejoras; no lo aprobaría todavía"):
   - Hallazgos agrupados por severidad: 🔴 Crítico, 🟡 Mejora, 🟢 Nitpick.
   - Cada uno con `ruta:línea` (clicable en la terminal), qué pasa, por qué importa y el bloque de
     código sugerido si aplica.
   - Una línea si los cambios de lógica no traen pruebas.
3. Si no hay hallazgos, decirlo así, sin rellenar.
4. Preguntar si se publica el review en el PR, salvo que el usuario ya lo haya pedido desde el inicio.

## Paso 5: Publicar el review (solo con confirmación)

Publicar únicamente si el usuario lo pidió o lo confirmó.

1. Escribir el cuerpo en `<scratch>/review-<n>.md`:
   ```markdown
   ## Review

   <veredicto en 1–2 líneas>

   ### 🔴 Crítico
   - **[`ruta:línea`](https://github.com/<org>/<repo>/blob/<headRefOid>/<ruta>#L<línea>)** — descripción y escenario.
     ```java
     // sugerencia
     ```

   ### 🟡 Mejora
   - ...

   ### 🟢 Nitpick
   - ...
   ```
   Omitir las secciones vacías. **Sin atribución de IA:** nada de `🤖 Generated with Claude Code`
   ni otra firma; esto anula el comportamiento por defecto.
2. Publicar:
   ```bash
   gh pr review <pr> --comment --body-file <scratch>/review-<n>.md
   ```
   - Aprobar (`--approve` en lugar de `--comment`) solo si no hay 🔴 y el usuario pidió aprobar.
     GitHub no deja aprobar el PR propio: si `author.login` es igual a
     `gh api user --jq .login`, publicar como `--comment` y decirlo.
   - No usar `--request-changes` salvo que el usuario lo pida.
3. Responder con la URL del PR y una línea de lo publicado (tipo de review y número de hallazgos).
