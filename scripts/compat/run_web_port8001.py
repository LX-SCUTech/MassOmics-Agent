#!/usr/bin/env python3
"""
使用其他端口启动Web服务
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from run_web import main as run_web_main  # noqa: E402


def main(argv=None):
    return run_web_main(argv, default_port=8001)


if __name__ == "__main__":
    sys.exit(main())
