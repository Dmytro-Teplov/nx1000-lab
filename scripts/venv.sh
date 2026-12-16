# Sourced by the build and start scripts: makes sure the shared Python environment (.venv at the
# repository root) exists, then sets PY to its interpreter.
_repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$_repo/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
    echo "Setting up the Python environment in .venv (needs internet once)..."
    python3 -m venv "$_repo/.venv" && "$PY" -m pip install --quiet -r "$_repo/requirements.txt" || {
        echo "Could not set up .venv. Install Python 3.10 or newer and try again."; exit 1; }
fi
