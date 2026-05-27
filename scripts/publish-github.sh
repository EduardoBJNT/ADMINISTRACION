#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Uso:
  scripts/publish-github.sh "mensaje del commit"

Comportamiento:
  - valida repo git y autenticacion con gh
  - toma la rama actual
  - agrega todos los cambios versionados/no versionados no ignorados
  - crea commit con el mensaje indicado
  - hace push de la rama actual a GitHub por HTTPS usando gh como credential helper temporal
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
  usage
  exit 0
fi

COMMIT_MESSAGE="${1:-}"
if [[ -z "$COMMIT_MESSAGE" ]]; then
  echo "Falta el mensaje de commit."
  usage
  exit 1
fi

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "No estas dentro de un repositorio git."
  exit 1
fi

if ! command -v gh >/dev/null 2>&1; then
  echo "gh no esta instalado."
  exit 1
fi

if ! gh auth status >/dev/null 2>&1; then
  echo "gh no esta autenticado. Ejecuta: gh auth login -h github.com"
  exit 1
fi

BRANCH="$(git branch --show-current)"
if [[ -z "$BRANCH" ]]; then
  echo "No se pudo detectar la rama actual."
  exit 1
fi

REMOTE_URL="$(git remote get-url origin 2>/dev/null || true)"
if [[ -z "$REMOTE_URL" ]]; then
  echo "No existe remote origin."
  exit 1
fi

case "$REMOTE_URL" in
  git@github.com:*)
    REPO_PATH="${REMOTE_URL#git@github.com:}"
    ;;
  https://github.com/*)
    REPO_PATH="${REMOTE_URL#https://github.com/}"
    ;;
  *)
    echo "Remote origin no compatible con GitHub: $REMOTE_URL"
    exit 1
    ;;
esac

REPO_PATH="${REPO_PATH%.git}"
PUSH_URL="https://github.com/${REPO_PATH}.git"

if [[ -n "$(git status --short)" ]]; then
  git add -A
else
  echo "No hay cambios para publicar."
  exit 0
fi

if git diff --cached --quiet; then
  echo "No hay cambios staged despues de git add -A."
  exit 0
fi

git commit -m "$COMMIT_MESSAGE"

git \
  -c credential.helper='!gh auth git-credential' \
  push -u "$PUSH_URL" "HEAD:refs/heads/${BRANCH}"

echo "Push completado en ${BRANCH}."
