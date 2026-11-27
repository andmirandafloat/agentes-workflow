---
name: pendientes-pro
description: >-
  Recorre los repos del directorio actual que tienen rama deploy_PRO en origin y dice, por repo, qué cambios
  tuyos ya están en deploy_PRO pero no se han desplegado a producción, y qué PRs abiertos hacia deploy_PRO
  siguen sin merge y ya tienen todos los approves. El "desplegado" sale de los Deployments de GitHub del
  ambiente Production: el deploy de imagen (deploy.yml) y los manifiestos (setup-k8s.yml, job k8s-pro), porque
  el merge a deploy_PRO no despliega. También avisa qué cambios de otros se irían en el mismo deploy. Solo
  lectura: no hace fetch, merge ni despliegues. Úsalo cuando digan "qué tengo pendiente de desplegar a PRO",
  "qué cambios míos no están en producción", "qué falta subir a PRO", "PRs aprobados a deploy_PRO",
  "revisa los repos con cambios sin desplegar" o invoquen /pendientes-pro.
argument-hint: "[todos] [repo ...]  (sin argumentos: solo lo tuyo, en todos los repos del directorio)"
---

# Pendientes de despliegue a PRO

`pendientes_pro.py`, en el directorio base de esta skill, hace todo el trabajo con `gh` y en solo lectura.
No hace `git fetch` ni toca los repos locales. Del directorio solo toma la lista de repos, leyendo el
`origin` de cada uno.

## Supuestos del equipo

El script asume esta forma de desplegar; si la del equipo es otra, ajusta las constantes del inicio del script
(`RAMA`, `AMBIENTES_PRO`, `NO_RUNTIME`, `K8S*`) y la detección de workflows en `despliegues_exitosos`:

- La rama de producción es `deploy_PRO`.
- El merge a `deploy_PRO` no despliega. El despliegue lo hacen workflows manuales con aprobación, que registran
  Deployments de GitHub en el ambiente `Production`.
- Los manifiestos de Kubernetes viven en `kubernetes/` (o `k8s/`), con overlays por ambiente.

## Qué cuenta como "desplegado"

El script lee los **Deployments de GitHub** del ambiente `Production` y, por la corrida que generó cada uno,
distingue dos tipos:

| Tipo | Workflow | Qué lleva a PRO |
|---|---|---|
| Imagen | `deploy*.yml` o `release*.yml` (por ejemplo `deploy.yml`, `deploy-cloudfunction.yml`) | El código: build de la imagen y su despliegue |
| Manifiestos | `setup-k8s.yml` (job `k8s-pro`) | `kubectl apply -k kubernetes/overlays/pro`. Solo corre en un push que cambie `overlays/pro` |

Con el commit del último despliegue exitoso de cada tipo, compara contra `deploy_PRO` y clasifica cada PR
que entró después según sus archivos:

- **Código** (cualquier archivo fuera de lo siguiente): necesita deploy de imagen.
- **Manifiestos** (`kubernetes/`, sin contar `overlays/dev` ni `overlays/qa`): necesita `setup-k8s` a PRO.
  Si solo toca `kubernetes/base`, lo avisa, porque `setup-k8s` no corre hasta que cambie `overlays/pro`.
- **Sin efecto en PRO** (`.github/`, docs, `*.md`, pruebas, configuración del repo): no hace falta
  desplegarlo, y el reporte solo lo menciona.

Un cambio cuenta como **tuyo** si eres autor del PR o de algún commit del PR. Para eso usa tu login de
`gh` y tu `git config --global user.email`. Un PR abierto tiene **todos los approves** si
`reviewDecision` es `APPROVED`. En repos sin regla de reviews, basta con al menos un approve, ningún
"changes requested" y ningún review pendiente. Los drafts aprobados también se muestran, marcados como draft.

## Pasos

1. **Armar los argumentos** a partir de `$ARGUMENTS` o del mensaje:
   - `todos` ("de todos", "de cualquiera") → `--todos`: incluye cambios y PRs de cualquier autor.
   - Nombres de repo → `--repo <nombre>` por cada uno (vale el nombre de la carpeta o del repo).
   - Otra identidad que también cuente como tuya → `--autor <login-o-email>`.
   - Si piden el resultado para procesarlo → `--json`.

2. **Correr el script** desde el directorio actual con la herramienta Bash y `timeout` de 300000. Suele
   tardar entre 20 y 90 s.
   ```bash
   python "<directorio-base-de-la-skill>/pendientes_pro.py" [--todos] [--repo X] [--autor X] [--json]
   ```
   Si el directorio actual es un repo, revisa solo ese. Si `gh` no tiene sesión, sugerir `! gh auth login`.

3. **Responder** empezando por el resultado en una línea, por ejemplo: "Tienes cambios sin desplegar en 2
   repos y 1 PR aprobado esperando merge". Después:
   - Una tabla con una fila por repo con pendientes:

     | Repo | En PRO desde | Tuyos sin desplegar | PRs aprobados sin merge |
     |---|---|---|---|
     | pedidos | `f4787c7`, 20-oct 23:17 | #196, #204 (imagen); #191 (solo base k8s) | — |

   - Debajo, en una línea por repo cuando aplique:
     - Los cambios de otros que se irían en el mismo deploy, con su autor.
     - Los manifiestos pendientes.
     - Los avisos ⚠️, por ejemplo que en PRO corre un commit que no está en `deploy_PRO`.
     - Si el último deploy terminó en `failure` aunque el despliegue haya salido bien (por ejemplo, falló un paso
       posterior como el tag o el release).
     - Los PRs aprobados en draft, o con `mergeable` distinto de `CLEAN`: `BLOCKED`, `BEHIND`, `DIRTY`
       (conflictos) o `UNSTABLE` (checks fallando).
   - Al final, una línea con los repos sin pendientes, los que no tienen `deploy_PRO`, los que no tienen
     despliegue de imagen registrado y los que no se pudieron leer.
   - Las fechas van en hora CDMX, como las imprime el script (cambia `CDMX` si el equipo está en otra zona).

## Reglas

- **Solo lectura.** No mergear, aprobar ni lanzar workflows de despliegue por cuenta propia. Si el usuario pide
  desplegar o mergear, es producción: confirmar explícitamente qué repo, qué versión y qué cambios de otros se van
  con el deploy antes de ejecutar nada. El despliegue a producción lo aprueba una persona.
- No inventar el estado del clúster. El script dice lo que registró GitHub. Si el usuario quiere
  confirmarlo contra lo que corre, hay que comparar la imagen del deployment en el clúster (`kubectl get deploy
  -n <namespace> -o wide` o `kubectl get rs`), con una sesión vigente en la nube del equipo.

## Relación con otras skills

- `registrar-despliegues-pro` importa `pendientes_pro.py`, en particular `despliegues_exitosos`, `compare`,
  `detalle_prs`, `clasificar` y `pr_es_mio`. Si cambias esas funciones o `PR_CAMPOS` (usa `headRefName`),
  corre también esa skill en modo prueba.
- Después de que un cambio tuyo se despliegue, sugerir `/registrar-despliegues-pro` para anotarlo en la hoja de
  despliegues.

## Limitaciones conocidas

- Solo ve los últimos 50 Deployments de `Production` y hasta 500 commits por comparación.
- No ve cambios aplicados a mano con `kubectl` (`patch`, `apply`). Un manifiesto puede salir pendiente aunque
  alguien lo haya aplicado directo.
- Los commits directos a `deploy_PRO` sin PR se listan, pero no se clasifican por archivos.
- Un repo sin workflow de despliegue que registre Deployments en `Production` sale como "sin despliegue de imagen
  registrado".
