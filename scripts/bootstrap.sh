#!/usr/bin/env bash
#
# bootstrap.sh — create/repair the flickr-viz project skeleton.
#
# Lives inside the repository at scripts/bootstrap.sh and operates on its own
# project root (the parent of this script's directory), so it can be run from
# any working directory.
#
# Idempotent: safe to re-run; never overwrites existing files.
#
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

echo "==> Ensuring project skeleton at ${ROOT}"

mkdir -p "${ROOT}"/{docs,scripts}

# ---------------------------------------------------------------------------
# Backend (FastAPI + Pydantic). Layered: api -> services -> repositories.
# ---------------------------------------------------------------------------
mkdir -p "${ROOT}"/backend/app/{api/routes,core,models,services,repositories}
mkdir -p "${ROOT}"/backend/tests/{unit,integration}

# ---------------------------------------------------------------------------
# Frontend (Vite + React 19 + TS + Tailwind + Shadcn UI).
# `src/components/ui` is reserved for generated Shadcn primitives.
# ---------------------------------------------------------------------------
mkdir -p "${ROOT}"/frontend/public
mkdir -p "${ROOT}"/frontend/src/{components/ui,features,hooks,lib,types,pages,styles}

# ---------------------------------------------------------------------------
# Local-only data artifacts. Git-ignored, created empty with .gitkeep.
#   data/raw       -> Hugging Face dataset cache / downloaded Flickr8k images
#   data/processed -> normalized captions, manifests, thumbnails
#   data/lancedb   -> embedded LanceDB tables (vector index)
# ---------------------------------------------------------------------------
mkdir -p "${ROOT}"/data/{raw,processed,lancedb}

# Placeholder files so empty dirs survive version control where appropriate.
for d in \
  "${ROOT}/backend/app/api/routes" \
  "${ROOT}/backend/app/core" \
  "${ROOT}/backend/app/models" \
  "${ROOT}/backend/app/services" \
  "${ROOT}/backend/app/repositories" \
  "${ROOT}/backend/tests/unit" \
  "${ROOT}/backend/tests/integration" \
  "${ROOT}/frontend/src/components/ui" \
  "${ROOT}/frontend/src/features" \
  "${ROOT}/frontend/src/hooks" \
  "${ROOT}/frontend/src/lib" \
  "${ROOT}/frontend/src/types" \
  "${ROOT}/frontend/src/pages" \
  "${ROOT}/frontend/src/styles" \
  "${ROOT}/docs" \
  "${ROOT}/scripts" \
; do
  touch "${d}/.gitkeep"
done

# Python package markers.
find "${ROOT}/backend/app" -type d -exec touch {}/__init__.py \;
touch "${ROOT}/backend/tests/__init__.py"

# Data dirs are ignored wholesale, but keep the shape locally.
touch "${ROOT}"/data/{raw,processed,lancedb}/.gitkeep

echo "==> Tree:"
command -v tree >/dev/null 2>&1 \
  && tree -a -I '.git|node_modules|.venv' -L 4 "${ROOT}" \
  || find "${ROOT}" -maxdepth 4 -not -path '*/.git/*' -print | sort

cat <<'EOF'

==> Next steps (do NOT run automatically — review first):
    1. git init            (from the project root)
    2. Backend env:   python3.12 -m venv backend/.venv && source backend/.venv/bin/activate
    3. Frontend env:  npm create vite@latest frontend -- --template react-ts   (into existing dir)
    Application code is intentionally NOT scaffolded yet.
EOF
