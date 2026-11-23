"""
Web前端配置文件
"""
from pathlib import Path
import os
from dotenv import load_dotenv
from src.runtime_paths import resolve_runtime_paths

# 加载环境变量
load_dotenv()

# 项目路径
PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUNTIME_PATHS = resolve_runtime_paths(PROJECT_ROOT)
WEB_ROOT = Path(__file__).resolve().parent
BACKEND_DIR = WEB_ROOT / "backend"
STATIC_DIR = WEB_ROOT / "static"

# 数据目录
DATA_DIR = RUNTIME_PATHS.database.parent
INPUTSPACE_ROOT = RUNTIME_PATHS.inputspace
OUTPUTSPACE_ROOT = RUNTIME_PATHS.outputspace
WORKSPACE_DIR = RUNTIME_PATHS.workspace
DATABASE_FILE_DIR = PROJECT_ROOT / "database_file"

# 数据库
DATABASE_PATH = RUNTIME_PATHS.database

# 文献库
LITERATURE_SOURCE_DIR = PROJECT_ROOT / "data" / "literature"
LITERATURE_PERSIST_DIR = PROJECT_ROOT / "data" / "literature_rag"

# API配置
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")

# Web服务
WEB_HOST = os.getenv("WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.getenv("WEB_PORT", "8000"))
