#!/usr/bin/env bash
# run.sh — helper for Digitalt2Commons.
#
#   ./run.sh            start the Flask dev server (local development only)
#   ./run.sh install    install the dependencies
#   ./run.sh migrate    create / update the database tables (flask init-db)
#   ./run.sh flask ...  any other flask command, e.g. ./run.sh flask make-admin "Name"
#
# On Toolforge, run "install" and "migrate" inside the webservice shell, with
# the tool's venv ($HOME/www/python/venv). The web service itself is started
# with "webservice python3.13 start", never with the dev server.

# Started with "sh run.sh"? Run again with bash.
if [ -z "${BASH_VERSION:-}" ]; then
    exec bash "$0" "$@"
fi
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

line="═══════════════════════════════════════"

# The venv the app runs in: the active one, else Toolforge's, else none (uv).
VENV="${VIRTUAL_ENV:-}"
if [ -z "$VENV" ] && [ -x "$HOME/www/python/venv/bin/python" ]; then
    VENV="$HOME/www/python/venv"
fi

find_uv() {
    for candidate in "$(command -v uv 2>/dev/null || true)" "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv"; do
        if [ -n "$candidate" ] && [ -x "$candidate" ]; then
            echo "$candidate"
            return 0
        fi
    done
    return 1
}

flask_cmd() {
    if [ -n "$VENV" ]; then
        "$VENV/bin/flask" --app wsgi "$@"
    else
        local uv
        uv="$(find_uv)" || {
            echo "✗ No venv and no uv. Install uv (https://docs.astral.sh/uv/) or create a venv." >&2
            exit 1
        }
        "$uv" run flask --app wsgi "$@"
    fi
}

install_deps() {
    if [ -n "$VENV" ]; then
        echo "→ Installing requirements.txt into $VENV"
        "$VENV/bin/pip" install --quiet --upgrade pip
        "$VENV/bin/pip" install --quiet -r requirements.txt
    else
        local uv
        uv="$(find_uv)" || {
            echo "✗ uv is not installed: https://docs.astral.sh/uv/getting-started/installation/" >&2
            exit 1
        }
        echo "→ Syncing dependencies with uv ($uv)"
        "$uv" sync --quiet
    fi
}

command="${1:-dev}"
case "$command" in
    install)
        install_deps
        echo "✓ Dependencies installed."
        ;;
    migrate)
        echo "$line"
        echo "  Digitalt2Commons — database migrations"
        echo "$line"
        flask_cmd init-db
        ;;
    flask)
        shift
        flask_cmd "$@"
        ;;
    dev)
        echo "$line"
        echo "  Digitalt2Commons — Flask dev server"
        echo "$line"
        if [ ! -f .env ] && [ ! -f config.toml ]; then
            echo "! No .env or config.toml: copying .env.example to .env (fill in the OAuth client)."
            cp .env.example .env
        fi
        if [ -z "$VENV" ]; then
            install_deps
        fi
        echo "→ Starting Flask at http://localhost:${PORT:-5000}"
        echo "$line"
        flask_cmd run --debug --port "${PORT:-5000}"
        ;;
    -h|--help|help)
        sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'
        ;;
    *)
        echo "Unknown command: $command (try: ./run.sh help)" >&2
        exit 2
        ;;
esac
