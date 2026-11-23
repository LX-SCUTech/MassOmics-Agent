#!/usr/bin/env python3
"""
MOA_complete Web统一启动入口
"""

import argparse
import importlib
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent


def _port(value):
    try:
        port = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError("端口必须是 1..65535 的整数") from None
    if not 1 <= port <= 65535:
        raise argparse.ArgumentTypeError("端口必须是 1..65535 的整数")
    return port


def _check_environment():
    print(f"项目根目录: {PROJECT_ROOT}")
    print("测试关键模块导入...")
    for module_name in ("src.platform_utils", "fastapi", "uvicorn"):
        try:
            module = importlib.import_module(module_name)
            if module_name == "src.platform_utils":
                getattr(module, "check_agent_runtime")
        except Exception as error:
            print(f"✗ {module_name} 导入失败: {error}")
            if module_name in ("fastapi", "uvicorn"):
                print("  请先运行: bash scripts/setup/install_web_deps.sh")
            return False
        print(f"✓ {module_name} 导入成功")

    webapp_path = PROJECT_ROOT / "web_frontend" / "backend" / "webapp.py"
    if not webapp_path.exists():
        print(f"✗ webapp.py 不存在: {webapp_path}")
        print("  迁移参考: temporary_script/migration/integrate_files.sh；会覆盖源码，运行前需单独确认")
        return False
    print("✓ webapp.py 存在")
    return True


def main(argv=None, default_port=8888, check_before_start=False):
    parser = argparse.ArgumentParser(description="MOA_complete Web服务启动")
    parser.add_argument("--host", default="0.0.0.0", help="监听地址（默认：0.0.0.0）")
    parser.add_argument("--port", type=_port, default=str(default_port), help=f"监听端口（默认：{default_port}）")
    parser.add_argument("--check", action="store_true", help="仅预检依赖和 webapp 文件，不启动服务")
    args = parser.parse_args(argv)

    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))

    try:
        if args.check or check_before_start:
            if not _check_environment():
                return 1
        if args.check:
            return 0

        print("=" * 60)
        print(f"  MOA_complete Web服务启动 ({args.host}:{args.port})")
        print("=" * 60)
        print()

        import uvicorn

        uvicorn.run(
            "web_frontend.backend.webapp:app",
            host=args.host,
            port=args.port,
            reload=False,
            log_level="info"
        )
    except KeyboardInterrupt:
        print("\n\n✓ 服务已停止")
    except Exception as error:
        print(f"\n✗ 启动失败: {error}")
        import traceback

        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
