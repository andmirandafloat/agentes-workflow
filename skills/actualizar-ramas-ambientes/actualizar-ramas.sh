#!/usr/bin/env bash
# Actualiza las ramas locales de ambiente (deploy_DEV, deploy_QA, deploy_PRO) con lo que hay en origin.
# Solo avanza ramas (fast-forward). Si una rama local tiene commits que no están en origin, no la toca.
#
# Uso: actualizar-ramas.sh [--dry-run] [DEV|QA|PRO|deploy_X ...]
#   Sin ramas: las tres. --dry-run: muestra lo que haría sin cambiar nada.

set -u

dry_run=false
ramas=()
for arg in "$@"; do
  case "$arg" in
    --dry-run) dry_run=true ;;
    *)
      upper=$(printf '%s' "$arg" | tr '[:lower:]' '[:upper:]')
      case "$upper" in
        DEV|QA|PRO) ramas+=("deploy_$upper") ;;
        DEPLOY_DEV|DEPLOY_QA|DEPLOY_PRO) ramas+=("deploy_${upper#DEPLOY_}") ;;
        *) echo "ERROR: rama no reconocida: $arg (usa DEV, QA, PRO o deploy_DEV/deploy_QA/deploy_PRO)"; exit 2 ;;
      esac
      ;;
  esac
done
[ ${#ramas[@]} -eq 0 ] && ramas=(deploy_DEV deploy_QA deploy_PRO)

if ! git rev-parse --git-dir >/dev/null 2>&1; then
  echo "ERROR: el directorio actual no es un repositorio git"
  exit 2
fi
if ! git remote get-url origin >/dev/null 2>&1; then
  echo "ERROR: el repositorio no tiene remoto origin"
  exit 2
fi

echo "REPO: $(git rev-parse --show-toplevel)"
$dry_run && echo "MODO: simulación (no se cambia nada)"

if ! git fetch origin --prune --quiet; then
  echo "ERROR: falló git fetch origin"
  exit 1
fi

actual=$(git branch --show-current)
# Ramas abiertas en otros worktrees: no se pueden mover sin entrar a ese worktree.
toplevel=$(git rev-parse --show-toplevel)
otros_worktrees=$(git worktree list --porcelain | awk -v top="$toplevel" '
  /^worktree / { wt = substr($0, 10) }
  /^branch /   { if (wt != top) print substr($0, 8) }')

corto() { git rev-parse --short "$1"; }
fallas=0

for rama in "${ramas[@]}"; do
  remota="refs/remotes/origin/$rama"
  local_ref="refs/heads/$rama"

  if ! git rev-parse --verify -q "$remota" >/dev/null; then
    echo "OMITIDA   $rama: no existe en origin"
    continue
  fi

  if ! git rev-parse --verify -q "$local_ref" >/dev/null; then
    if $dry_run; then
      echo "CREARÍA   $rama: no existe en local; se crearía en $(corto "$remota") siguiendo a origin/$rama"
    else
      git branch --quiet --track "$rama" "origin/$rama"
      echo "CREADA    $rama: en $(corto "$remota") siguiendo a origin/$rama"
    fi
    continue
  fi

  read -r adelante atras < <(git rev-list --left-right --count "$local_ref...$remota")

  if [ "$adelante" -eq 0 ] && [ "$atras" -eq 0 ]; then
    echo "AL_DIA    $rama: $(corto "$local_ref")"
    continue
  fi

  if [ "$adelante" -gt 0 ]; then
    if [ "$atras" -gt 0 ]; then
      echo "DIVERGE   $rama: $adelante commit(s) locales que no están en origin y $atras de origin que faltan en local; no se toca"
    else
      echo "ADELANTE  $rama: $adelante commit(s) locales que no están en origin; no se toca"
    fi
    git log --oneline --no-decorate "$remota..$local_ref" | head -10 | sed 's/^/          local: /'
    continue
  fi

  antes=$(corto "$local_ref")
  despues=$(corto "$remota")

  if printf '%s\n' "$otros_worktrees" | grep -qx "$local_ref"; then
    echo "OMITIDA   $rama: está abierta en otro worktree; le faltan $atras commit(s) de origin"
    continue
  fi

  if $dry_run; then
    echo "AVANZARÍA $rama: $antes -> $despues ($atras commit(s))"
    continue
  fi

  if [ "$rama" = "$actual" ]; then
    # Rama actual: avanzar también el working tree. Git se niega si algún cambio local se pisaría.
    if salida=$(git merge --ff-only --quiet "$remota" 2>&1); then
      echo "AVANZADA  $rama: $antes -> $despues ($atras commit(s)); era la rama actual, se actualizó el working tree"
    else
      echo "FALLÓ     $rama: es la rama actual y git no pudo avanzarla (¿cambios locales en archivos que cambian en origin?)"
      printf '%s\n' "$salida" | head -10 | sed 's/^/          git: /'
      fallas=$((fallas + 1))
    fi
  else
    git update-ref -m "actualizar-ramas-ambientes: fast-forward a origin/$rama" "$local_ref" "$remota" "$(git rev-parse "$local_ref")"
    echo "AVANZADA  $rama: $antes -> $despues ($atras commit(s))"
  fi
done

exit $(( fallas > 0 ? 1 : 0 ))
