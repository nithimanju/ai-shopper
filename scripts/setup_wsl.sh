#!/usr/bin/env bash
# One-time setup inside WSL Ubuntu (or any Linux). Run from the repo root:
#   bash scripts/setup_wsl.sh
# Uses uv to get Python 3.11 (Ubuntu 26.04 ships only 3.14, which the pinned Playwright's greenlet predates).
# The venv lives outside /mnt/c (much faster on WSL) and is linked as .venv.
set -euo pipefail

VENV="${SHOPPER_VENV:-$HOME/.venvs/ai-shopper}"
PY_VERSION="${SHOPPER_PYTHON_VERSION:-3.11}"
export PATH="$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null; then
  echo "uv not found. Install it once with:"
  echo "  python3 -m venv ~/.venvs/uv-bootstrap && ~/.venvs/uv-bootstrap/bin/pip install uv"
  echo "  mkdir -p ~/.local/bin && ln -sfn ~/.venvs/uv-bootstrap/bin/uv ~/.local/bin/uv"
  exit 1
fi

uv python install "$PY_VERSION"
uv venv --allow-existing --python "$PY_VERSION" "$VENV"
uv pip install --python "$VENV/bin/python" -r requirements.txt
"$VENV/bin/playwright" install chromium
ln -sfn "$VENV" .venv
echo "Ready. Activate with: source .venv/bin/activate"
echo "Chromium system libraries (once, needs sudo): sudo $VENV/bin/playwright install-deps chromium"
