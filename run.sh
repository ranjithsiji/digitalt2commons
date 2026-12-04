#!/usr/bin/env bash
# run.sh — helper for Digitalt2Commons.
#
#   ./run.sh            start the Flask dev server (local development only)
#   ./run.sh install    uv sync the packages (into the active / Toolforge venv if any)
#   ./run.sh venv       rebuild the Toolforge venv ($HOME/www/python/venv) with uv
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
        if [ -x "$VENV/bin/flask" ]; then
            "$VENV/bin/flask" --app wsgi "$@"
        elif [ -x "$VENV/bin/python" ] && "$VENV/bin/python" -c "import flask" 2>/dev/null; then
            "$VENV/bin/python" -m flask --app wsgi "$@"
        else
            echo "✗ Flask is not installed in $VENV." >&2
            echo "  Run ./run.sh install first (uv sync into it), or ./run.sh venv to rebuild it." >&2
            exit 1
        fi
    else
        local uv
        uv="$(find_uv)" || {
            echo "✗ No venv and no uv. Install uv (https://docs.astral.sh/uv/) or create a venv." >&2
            exit 1
        }
        "$uv" run flask --app wsgi "$@"
    fi
}

# Toolforge's web service runs in this venv; it gets no dev packages.
TOOLFORGE_VENV="$HOME/www/python/venv"

install_deps() {
    local uv=""
    uv="$(find_uv)" || true
    if [ -n "$uv" ]; then
        if [ -n "$VENV" ]; then
            # uv sync normally installs into the project's .venv; point it at
            # the venv the app runs in instead.
            local extra=()
            if [ "$VENV" = "$TOOLFORGE_VENV" ]; then
                extra=(--no-dev)
            fi
            echo "→ uv sync into $VENV"
            UV_PROJECT_ENVIRONMENT="$VENV" "$uv" sync --locked ${extra[@]+"${extra[@]}"}
        else
            echo "→ uv sync ($uv)"
            "$uv" sync --locked
        fi
    elif [ -n "$VENV" ] && [ -x "$VENV/bin/pip" ]; then
        echo "! uv not found: installing requirements.txt with pip into $VENV"
        "$VENV/bin/pip" install --quiet -r requirements.txt
    else
        echo "✗ uv is not installed: curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
        exit 1
    fi
}

rebuild_venv() {
    # Make the venv again with the system's Python (on Toolforge: the
    # webservice image's python3.13, so run this in "webservice python3.13
    # shell"), then install the packages with uv.
    local uv
    uv="$(find_uv)" || {
        echo "✗ uv is not installed: curl -LsSf https://astral.sh/uv/install.sh | sh" >&2
        exit 1
    }
    local target="${VENV:-$TOOLFORGE_VENV}"
    local version
    version="$(cat .python-version 2>/dev/null || echo 3.13)"
    echo "→ Rebuilding $target with the system Python $version"
    "$uv" venv --clear --no-managed-python --python "$version" "$target"
    VENV="$target"
    install_deps
}

command="${1:-dev}"
case "$command" in
    install)
        install_deps
        echo "✓ Dependencies installed."
        ;;
    venv)
        rebuild_venv
        echo "✓ venv rebuilt. Restart the web service: webservice python3.13 restart"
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
        sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
        ;;
    *)
        echo "Unknown command: $command (try: ./run.sh help)" >&2
        exit 2
        ;;
esac
