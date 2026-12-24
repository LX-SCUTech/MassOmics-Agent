#!/bin/bash
set -euo pipefail

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON="${PYTHON:-python}"

"$PYTHON" -c 'import sys; sys.exit("Python >= 3.10 required" if sys.version_info < (3, 10) else 0)'
"$PYTHON" -m pip install --retries 1 --timeout 30 -e "$PROJECT_ROOT[web,quality-gates]"
"$PYTHON" -m pip check
"$PYTHON" "$PROJECT_ROOT/run_web.py" --check
