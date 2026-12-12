#!/bin/sh
# Run the whole test suite on Linux in Docker - also from Windows, where the
# end-to-end tests (real RTU traffic over pseudo-terminals) are skipped.
#   sh scripts/test-linux.sh [pytest args]
set -e
cd "$(dirname "$0")/.."
src="$(pwd)"
command -v cygpath >/dev/null 2>&1 && src="$(cygpath -w "$src")"
MSYS_NO_PATHCONV=1 docker run --rm -v "$src:/src:ro" python:3.12-slim sh -c '
  cp -r /src /w && cd /w && rm -rf .venv .pytest_cache &&
  pip install -q --root-user-action=ignore --disable-pip-version-check -r requirements-dev.txt &&
  python -m pytest -p no:cacheprovider "$@"' sh "$@"
