# Web 入口与静态资源

从项目根目录使用一个正式启动实现：

```bash
python run_web.py --host 127.0.0.1 --port 8888
python run_web.py --check
```

默认监听地址仍为 `0.0.0.0`，默认端口 8888；端口必须为 1—65535。
`--check` 只检查平台模块、FastAPI、Uvicorn 和应用文件，不导入会创建数据库的 `webapp`。
因此预检成功不表示 `langchain_openai`、MCP 等完整运行依赖已满足。

`scripts/compat/run_web_port8001.py` 和 `scripts/compat/run_web_simple.py`（项目根相对路径）
是兼容包装，默认端口分别为 8001、8000；
后者保留启动前基础检查。两个入口均可用 `--port`、`--host`、`--check`，不再独立维护启动逻辑。

## 唯一活动资源

| 资源 | 服务路径 | 维护位置 |
|---|---|---|
| 页面 | `/` | `index.html` |
| JavaScript | `/static/app.js` | `static/app.js` |
| CSS | `/static/styles.css` | `static/styles.css` |

页面使用带版本参数的静态资源 URL。修改活动资源时同时维护 `index.html` 的版本参数。
`web_frontend/app.js`、`web_frontend/styles.css` 内容与活动版不同，保留为待核实的旧文件，
不是当前服务入口；不要同步修改它们，也不要将两份拼接合并。未获删除授权，不删除或覆盖。
当前源码引用检查未发现其他页面使用这两份旧资源；不能据此推断外部部署没有引用。

## 验证与数据边界

```bash
python -m pytest tests/test_web_entrypoints.py
python temporary_script/organization/verify_web_http.py
```

第二条命令需要完整 Web 依赖，在随机本机端口运行真实 Uvicorn/应用；数据库位于临时目录，
不执行真实会话迁移，文献预热显式关闭。验证页面、静态文件内容和旧 URL 的 404。
2026-09-10 使用 `/home/luxiang/anaconda/envs/MOA/bin/python` 执行通过；未安装或更改依赖。

2026-09-11 起，真实应用导入不建库、不迁移目录。CLI/Web 使用同一运行路径解析器，
新数据库默认位于 `runtime/web/`，旧数据库在无显式配置时兼容使用并提示。
标题修改保持 storage_slug，不再隐式搬移会话文件。SQLite 操作与请求模型分别位于
`backend/session_repository.py` 和 `backend/request_models.py`。
非活动旧版 `app.js` / `styles.css` 已经确认归档到
`temporary_script/archive/20260911-legacy/web_frontend/`（项目根相对路径）；正式 `static/` 文件不变。
归档后本机实际 HTTP 检查通过，旧 URL 仍返回 404。
按用户更新后的范围，结果、工作目录与真实数据库已同盘移动到外部运行根，inputspace 不动。
旧位置保留兼容软链接，无需修改 `.env`；未读取真实会话正文，详情见
[运行目录迁移](../docs/maintenance/runtime-migration.md)。
