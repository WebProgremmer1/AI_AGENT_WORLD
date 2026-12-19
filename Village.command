#!/bin/sh
# Run the local source even if cloud sync hides the editable installation's .pth file.
set -eu
cd "$(dirname "$0")"
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
if [ "$#" -eq 0 ]; then
    set -- village --village first_contact_frontier
fi
if [ -x .venv/bin/civilization ]; then
    exec .venv/bin/civilization "$@"
fi
export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"
exec uv run --locked civilization "$@"
