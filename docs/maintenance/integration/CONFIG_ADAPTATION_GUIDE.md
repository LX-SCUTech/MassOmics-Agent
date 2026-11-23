# 配置适配完整指南

> 定位：一次性集成参考，非当前项目的安装或启动流程。正文保留原集成方案，不作为当前状态或验证结论。涉及覆盖源码、写入 `.env`、删除目录的操作，必须单独确认后才能执行；不要整段复制运行。当前入口见 [文档导航](../../README.md)。

## 🎯 需要修改的配置文件

### 1. webapp.py 路径配置

**位置**: `web_frontend/backend/webapp.py`

**需要修改的行** (第59-71行):

```python
# 原配置 (MOA_cyh)
PROJECT_ROOT = Path(__file__).resolve().parents[2]  # MOA_cyh根目录
WEB_ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = WEB_ROOT / "static"
DB_PATH = WEB_ROOT / "data" / "sessions.sqlite3"

INPUTSPACE_ROOT = PROJECT_ROOT / "inputspace"
OUTPUTSPACE_ROOT = PROJECT_ROOT / "outputspace"
WORKSPACE_DIR = PROJECT_ROOT / "workspace"
DATABASE_FILE_DIR = PROJECT_ROOT / "database_file"
```

**修改为** (MOA_complete):

```python
# 新配置 (MOA_complete)
PROJECT_ROOT = Path(__file__).resolve().parents[2]  # MOA_complete根目录
WEB_ROOT = Path(__file__).resolve().parents[1]      # web_frontend目录
STATIC_DIR = WEB_ROOT / "static"
DB_PATH = WEB_ROOT / "data" / "sessions.sqlite3"

INPUTSPACE_ROOT = PROJECT_ROOT / "inputspace"       # 已存在 ✅
OUTPUTSPACE_ROOT = PROJECT_ROOT / "outputspace"     # 已存在 ✅
WORKSPACE_DIR = PROJECT_ROOT / "workspace"           # 需创建
DATABASE_FILE_DIR = PROJECT_ROOT / "database_file"   # 需创建
```

**修改说明**: 
- 路径计算方式保持不变（因为目录结构一致）
- 只需确保注释正确
- 实际上**无需修改代码**，只需确保目录存在

---

### 2. .env 环境变量配置

**位置**: `.env` (项目根目录)

**必需配置**:

```bash
# LLM API配置 (必需)
OPENAI_API_KEY=sk-your-actual-api-key-here
OPENAI_BASE_URL=https://api.openai.com/v1

# 如果使用阿里云DashScope
# OPENAI_API_KEY=sk-your-dashscope-key
# OPENAI_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1

# Web服务配置 (可选)
WEB_HOST=0.0.0.0
WEB_PORT=8000

# 文献库路径 (可选)
LITERATURE_SOURCE_DIR=data/literature
LITERATURE_PERSIST_DIR=data/literature_rag

# 数据库路径 (可选)
DATABASE_PATH=web_frontend/data/sessions.sqlite3
```

**修改步骤**:
1. 复制.env.example为.env (如果存在)
2. 编辑.env文件
3. 填入实际的API Key

---

### 3. 导入路径配置

**检查文件**: `web_frontend/backend/` 下的所有.py文件

**可能需要修改的导入**:

```python
# 如果有这样的导入
from src.platform_utils import xxx

# 需要改为
import sys
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))
from src.platform_utils import xxx
```

**实际情况**: 
- MOA_cyh的导入路径已经正确
- 使用相对导入或PROJECT_ROOT
- **通常无需修改** ✅

---

## 🔧 自动化配置步骤

### 使用temporary_script/migration/adapt_config.py脚本

```bash
cd /data2/luxiang/MOA_complete

# 运行配置适配脚本
python temporary_script/migration/adapt_config.py
```

**脚本功能**:
1. ✅ 检查目录结构
2. ✅ 适配webapp.py路径（如需要）
3. ✅ 创建web_frontend/config.py
4. ✅ 创建.env文件模板
5. ✅ 适配导入路径（如需要）

---

## 📋 手动配置步骤

如果不想使用自动化脚本，可以手动配置：

### 步骤1: 创建必需目录

```bash
cd /data2/luxiang/MOA_complete

mkdir -p web_frontend/data
mkdir -p web_frontend/backend
mkdir -p web_frontend/static
mkdir -p workspace
mkdir -p database_file
mkdir -p data/literature
mkdir -p data/literature_rag
```

### 步骤2: 创建.env文件

```bash
cat > .env << 'EOF'
OPENAI_API_KEY=your_api_key_here
OPENAI_BASE_URL=https://api.openai.com/v1
WEB_HOST=0.0.0.0
WEB_PORT=8000
EOF

# 编辑填入实际API Key
nano .env  # 或 vim .env
```

### 步骤3: 检查webapp.py路径

```bash
# 检查PROJECT_ROOT是否指向正确的目录
grep -n "PROJECT_ROOT" web_frontend/backend/webapp.py

# 输出应该是:
# PROJECT_ROOT = Path(__file__).resolve().parents[2]
```

### 步骤4: 创建配置文件

```bash
# 创建web_frontend/config.py
cat > web_frontend/config.py << 'EOF'
from pathlib import Path
import os
from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WEB_ROOT = Path(__file__).resolve().parent

OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")

WEB_HOST = os.getenv("WEB_HOST", "0.0.0.0")
WEB_PORT = int(os.getenv("WEB_PORT", "8000"))
EOF
```

---

## ✅ 配置验证

### 验证脚本

```bash
cd /data2/luxiang/MOA_complete

python << 'EOF'
from pathlib import Path
import sys

print("配置验证")
print("=" * 60)

# 检查目录
base = Path("/data2/luxiang/MOA_complete")
required = ["web_frontend/backend", "web_frontend/data", "inputspace", 
            "outputspace", "workspace", "plan"]

for d in required:
    path = base / d
    status = "✅" if path.exists() else "❌"
    print(f"{status} {d}")

# 检查.env
env_path = base / ".env"
if env_path.exists():
    content = env_path.read_text()
    has_key = "OPENAI_API_KEY" in content
    key_filled = "your_api_key_here" not in content
    
    print(f"\n.env 文件:")
    print(f"  {'✅' if has_key else '❌'} OPENAI_API_KEY 存在")
    print(f"  {'✅' if key_filled else '⚠️'} API Key {'已填写' if key_filled else '需填写'}")
else:
    print(f"\n❌ .env 文件不存在")

# 检查webapp.py
webapp = base / "web_frontend/backend/webapp.py"
if webapp.exists():
    print(f"\n✅ webapp.py 存在")
else:
    print(f"\n❌ webapp.py 不存在")

print("=" * 60)
EOF
```

---

## 🔍 关键配置项说明

### PROJECT_ROOT 路径计算

```python
# web_frontend/backend/webapp.py
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# 路径计算:
# __file__              = /data2/luxiang/MOA_complete/web_frontend/backend/webapp.py
# .resolve()            = (绝对路径)
# .parent               = /data2/luxiang/MOA_complete/web_frontend/backend
# .parents[1]           = /data2/luxiang/MOA_complete/web_frontend
# .parents[2]           = /data2/luxiang/MOA_complete  ← PROJECT_ROOT
```

**结论**: 路径计算自动适配，无需手动修改 ✅

### 目录依赖关系

```
MOA_complete (PROJECT_ROOT)
├── web_frontend (WEB_ROOT)
│   ├── backend/
│   │   └── webapp.py  ← 配置文件位置
│   ├── data/          ← 数据库目录
│   └── static/        ← 静态文件
├── inputspace/        ← 必需，已存在 ✅
├── outputspace/       ← 必需，已存在 ✅
├── workspace/         ← 必需，需创建
└── database_file/     ← 必需，需创建
```

---

## ⚠️ 常见配置问题

### 问题1: 找不到模块

**错误**: `ModuleNotFoundError: No module named 'web_frontend'`

**原因**: Python路径未正确设置

**解决**:
```python
# 在文件开头添加
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
```

### 问题2: 数据库连接失败

**错误**: `sqlite3.OperationalError: unable to open database file`

**原因**: web_frontend/data/ 目录不存在或无权限

**解决**:
```bash
mkdir -p web_frontend/data
chmod 755 web_frontend/data
```

### 问题3: API Key未配置

**错误**: `openai.error.AuthenticationError`

**原因**: .env文件未正确配置

**解决**:
```bash
# 编辑.env
nano .env

# 填入实际的API Key
OPENAI_API_KEY=sk-actual-key-here
```

### 问题4: 静态文件404

**错误**: 访问页面时CSS/JS加载失败

**原因**: STATIC_DIR路径错误

**解决**:
```python
# 确认webapp.py中
STATIC_DIR = WEB_ROOT / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
```

---

## 📝 配置检查清单

集成完成后，逐项检查：

- [ ] web_frontend/backend/webapp.py 存在
- [ ] web_frontend/data/ 目录存在且可写
- [ ] .env 文件存在
- [ ] .env 中OPENAI_API_KEY已填写
- [ ] inputspace/ 目录存在
- [ ] outputspace/ 目录存在
- [ ] workspace/ 目录存在
- [ ] database_file/ 目录存在
- [ ] plan/planner_postprocess.py 存在（修复文件）

---

## 🚀 完整配置流程

```bash
cd /data2/luxiang/MOA_complete

# 1. 运行配置适配脚本
python temporary_script/migration/adapt_config.py

# 2. 编辑.env文件，填入API Key
nano .env

# 3. 验证配置
python << 'EOF'
from pathlib import Path
print("验证配置...")
base = Path(".")
checks = {
    "webapp.py": base / "web_frontend/backend/webapp.py",
    ".env": base / ".env",
    "data/": base / "web_frontend/data",
    "workspace/": base / "workspace",
}
for name, path in checks.items():
    print(f"{'✅' if path.exists() else '❌'} {name}")
EOF

# 4. 测试启动
python run_web.py
```

---

## 📞 需要帮助？

如果配置遇到问题：

1. 检查temporary_script/migration/adapt_config.py的输出
2. 验证所有目录都存在
3. 确认.env文件格式正确
4. 查看错误日志

---

**准备好开始配置了吗？**

运行：
```bash
cd /data2/luxiang/MOA_complete
python temporary_script/migration/adapt_config.py
```
