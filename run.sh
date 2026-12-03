#!/usr/bin/env bash
# run.sh — start the Flask dev server in the uv-managed environment.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "═══════════════════════════════════════"
echo "  Digitalt2Commons — Flask dev server"
echo "═══════════════════════════════════════"

if ! command -v uv &>/dev/null; then
    echo "✗ uv is not installed: https://docs.astral.sh/uv/getting-started/installation/"
    exit 1
fi

if [ ! -f .env ] && [ ! -f config.toml ]; then
    echo "! No .env or config.toml: copying .env.example to .env (fill in the OAuth client)."
    cp .env.example .env
fi

echo "→ Syncing dependencies with uv..."
uv sync --quiet

echo "→ Starting Flask at http://localhost:${PORT:-5000}"
echo "═══════════════════════════════════════"
exec uv run flask --app wsgi run --debug --port "${PORT:-5000}"
