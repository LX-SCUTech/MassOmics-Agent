# MOA_complete 集成执行指南

> 定位：一次性集成参考，非当前项目的安装或启动流程。正文保留原集成方案，不作为当前状态或验证结论。涉及覆盖源码、写入 `.env`、删除目录的操作，必须单独确认后才能执行；不要整段复制运行。当前入口见 [文档导航](../../README.md)。

## 🚀 快速开始

所有集成脚本已准备就绪，按以下步骤执行：

### 方法1: 一键执行（推荐）

```bash
cd /data2/luxiang/MOA_complete

# 一键完成所有步骤
bash scripts/setup/install_web_deps.sh && bash temporary_script/migration/setup_test_env.sh && bash temporary_script/migration/integrate_files.sh
```

### 方法2: 分步执行

```bash
cd /data2/luxiang/MOA_complete

# 步骤1: 安装Web依赖 (约2-5分钟)
bash scripts/setup/install_web_deps.sh

# 步骤2: 创建测试环境 (约10秒)
bash temporary_script/migration/setup_test_env.sh

# 步骤3: 集成文件 (约20秒)
bash temporary_script/migration/integrate_files.sh
```

---

## 📋 已创建的脚本

| 脚本 | 功能 | 状态 |
|------|------|------|
| `scripts/setup/install_web_deps.sh` | 安装FastAPI等Web依赖 | ✅ |
| `temporary_script/migration/setup_test_env.sh` | 创建目录结构和配置 | ✅ |
| `temporary_script/migration/integrate_files.sh` | 复制MOA_cyh文件 | ✅ |
| `run_web.py` | 启动Web服务 | ✅ |

---

## 🔧 集成内容

### 将要集成的功能

✅ **Web前端**
- FastAPI后端 (webapp.py)
- 前端页面 (index.html, app.js)
- 静态资源 (styles.css)

✅ **作图模块**
- plot_renderer.py - 图表渲染
- semantic_plot_renderer.py - 语义化作图
- paper_plot_helpers.py - 论文图表
- plot_edit_service.py - 图表编辑

✅ **作图工具**
- tools/plots.py - 基础作图
- tools/opls.py - OPLS-DA
- tools/pathway.py - 通路图

✅ **Agent C**
- agent_c/figure_pipeline.py - 作图流水线
- agent_c/tea_paper_plots.py - 茶叶论文图

---

## 📊 集成后的目录结构

```
MOA_complete/
├── web_frontend/           ← 新增
│   ├── backend/
│   │   ├── webapp.py
│   │   ├── plot_renderer.py
│   │   └── ...
│   ├── static/
│   ├── data/
│   ├── index.html
│   └── app.js
├── tools/                  ← 新增
│   ├── plots.py
│   ├── opls.py
│   └── pathway.py
├── agent_c/                ← 新增
│   ├── figure_pipeline.py
│   └── tea_paper_plots.py
├── plan/                   ← 保留 (已修复)
│   ├── planner.py
│   ├── planner_postprocess.py
│   └── schema.py
├── run_web.py              ← 新增启动脚本
└── ...
```

---

## 🎯 启动Web服务

集成完成后，使用以下命令启动：

```bash
cd /data2/luxiang/MOA_complete

# 启动Web服务
python run_web.py
```

然后在浏览器访问: `http://localhost:8000`

---

## ✅ 验证清单

集成完成后，检查以下项目：

### 文件检查
- [ ] `web_frontend/backend/webapp.py` 存在
- [ ] `web_frontend/index.html` 存在
- [ ] `tools/plots.py` 存在
- [ ] `agent_c/figure_pipeline.py` 存在
- [ ] `.env` 文件存在

### 功能检查
- [ ] Web服务启动成功
- [ ] 可以访问 http://localhost:8000
- [ ] 可以上传数据
- [ ] Agent A规划功能正常
- [ ] 图表生成功能正常

---

## ⚠️ 常见问题

### 问题1: 依赖安装失败

```bash
# 解决方案: 更新pip
pip install --upgrade pip
# 重新安装
bash scripts/setup/install_web_deps.sh
```

### 问题2: 端口被占用

```bash
# 检查端口
lsof -i :8000

# 使用其他端口
uvicorn web_frontend.backend.webapp:app --port 8001
```

### 问题3: 导入错误

```bash
# 确保在MOA_complete目录下运行
cd /data2/luxiang/MOA_complete
python run_web.py
```

### 问题4: 文件未找到

```bash
# 重新运行集成脚本
bash temporary_script/migration/integrate_files.sh
```

---

## 🔄 回滚方案

如果集成出现问题，可以安全回滚：

```bash
# 删除新增的目录
rm -rf web_frontend tools agent_c workspace database_file

# MOA_complete的核心功能不受影响
# plan/planner_postprocess.py 等修复文件保持不变
```

---

## 📝 下一步

集成完成后的使用流程：

1. **启动Web服务**: `python run_web.py`
2. **访问界面**: 浏览器打开 http://localhost:8000
3. **上传数据**: 在Web界面上传LC-MS数据
4. **生成计划**: 输入分析需求，Agent A自动生成计划
5. **执行分析**: Agent B执行计划
6. **查看结果**: Agent C生成科研图表
7. **编辑图表**: 交互式编辑和导出

---

## 📞 需要帮助？

如果遇到问题：
1. 检查依赖是否完整安装
2. 查看错误日志
3. 确认文件路径正确
4. 验证.env配置

---

**准备好执行集成了吗？**

运行命令:
```bash
cd /data2/luxiang/MOA_complete && bash scripts/setup/install_web_deps.sh && bash temporary_script/migration/setup_test_env.sh && bash temporary_script/migration/integrate_files.sh
```
