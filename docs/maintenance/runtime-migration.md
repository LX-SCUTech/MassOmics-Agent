# 运行目录配置与显式复制迁移

## 配置契约

CLI 和 Web 共同使用 `src/runtime_paths.py`。解析器不加载 `.env`、不创建目录。

| 配置 | 默认与优先级 |
|---|---|
| `MOA_RUNTIME_ROOT` | 可选统一运行根；未设置时新数据库使用项目 `runtime/` |
| `MOA_INPUTSPACE` | 分项覆盖；否则为运行根/inputspace，未设运行根则保持项目 inputspace |
| `MOA_OUTPUTSPACE` | 分项覆盖；否则为运行根/outputspace，未设运行根则保持项目 outputspace |
| `MOA_WORKSPACE` | 分项覆盖；否则为运行根/workspace，未设运行根则保持项目 workspace |
| `MOA_PLANS_DIR` | 分项覆盖；默认输出根/plans |
| `MOA_WEB_DB_PATH` | 分项覆盖；默认运行根/web/sessions.sqlite3 |

相对配置值以项目根目录为基准，`~` 会展开。配置使用进程环境变量，不通过修改 `.env`
完成本次整理。文献源、模型、数据库文件等维护资源不自动混入运行根。

**兼容例外：** 未设置运行根和数据库覆盖时，如果旧的
`web_frontend/data/sessions.sqlite3` 存在，继续使用并在服务启动时警告。
不自动改用空数据库，也不在导入时连接数据库。数据库建表属于 Web 启动过程。

会话的 `storage_slug` 不再随显示标题变化。读取会话不搬迁目录；老的 workspace/uploads、
workspace/sessions 可通过定位逻辑继续访问。新上传/结果使用配置的根目录。

## 复制工具使用流程（不是本机已采用的移动方案）

1. 停止 Web、B 执行器及其他写入者。确定源配置仍指向旧位置，不要提前把运行根切到目标。
2. 预览。此命令只检查路径，不打开数据库、不读取结果正文、不复制或删除文件：

   ```bash
   python -m src.runtime_migration --destination /data2/luxiang/MOA_resources/MOA_complete_runtime
   ```

3. 确认磁盘空间、目标路径和源目录后，才显式执行：

   ```bash
   python -m src.runtime_migration --destination /data2/luxiang/MOA_resources/MOA_complete_runtime --apply
   ```

   工具复制 inputspace/outputspace/workspace，SQLite 使用在线备份 API，**源文件保留**。
   目标已存在、源目标重叠或源中有符号链接时拒绝覆盖，需人工处理。
   多目录复制不是跨文件事务；中途失败会保留已复制部分，不能直接覆盖重试或擅自删除。

4. 复制验收后设置 `MOA_RUNTIME_ROOT` 为目标，再启动服务。已有分项路径环境变量的优先级
   更高，切换时必须核对，不能留着旧覆盖却以为全部已迁移。
5. 验证会话、输入、输出可见性；出现问题时停写并恢复原配置。源清理须另行授权。

## 2026-09-11 原复制方案的预检记录

当时用户确认保留源的复制，但空间及符号链接预检未通过，未执行复制工具的 `--apply`：

| 源类别 | 普通文件数 | 字节数 |
|---|---:|---:|
| inputspace | 94 | 14,198,913,090 |
| outputspace | 2,248 | 53,004,866,563 |
| workspace | 0 | 0 |
| 会话数据库 | 1 | 36,864 |
| 合计 | 2,343 | 67,203,816,517 |

目标文件系统当时仅剩 57,757,409,280 字节，至少短缺约 9.45 GB，且还需要复制开销和安全余量。
outputspace 有 87 个绝对符号链接，均指向旧 outputspace 内现存文件；不读取目标正文。
当前复制工具拒绝链接。将来若要求独立迁移，应显式采用内部链接重定位并以合成测试验证，
不能简单原样复制链接、解引用重复复制或使用硬链接来掩盖空间不足。

这次预检没有写入目标。该复制方案随后被用户明确改为“除了 inputspace，其余直接移动”，见下节。

## 2026-09-11 实际移动结果

用户确认后使用 `temporary_script/organization/move_runtime.py` 完成同文件系统 rename，**没有复制**：

| 项目原位置 | 实际存储位置 | 原位置处理 |
|---|---|---|
| inputspace/ | 项目 inputspace/ | 完全保留，不移动、不转为链接 |
| outputspace/ | MOA_resources/MOA_complete_runtime/outputspace/ | 指向目标的兼容目录软链接 |
| workspace/ | MOA_resources/MOA_complete_runtime/workspace/ | 指向目标的兼容目录软链接 |
| web_frontend/data/sessions.sqlite3 | MOA_resources/MOA_complete_runtime/web/sessions.sqlite3 | 指向目标的兼容文件软链接 |

表中 MOA_resources 位于 `/data2/luxiang/` 下。运行数据物理上移出了源码目录，但旧路径继续有效，
不是完全取消旧路径依赖；87 个内部绝对链接及历史文件内可能保存的路径不需要修改。
不得删除原位的三个兼容链接，否则历史绝对路径可能失效。

未设置运行路径环境变量时，现有共享解析器通过 `Path.resolve()` 自动得到新位置；输入仍是原项目目录。
没有设置 `MOA_RUNTIME_ROOT`，没有修改 `.env`，数据库仍走旧路径兼容分支并可能打印兼容警告。
如果未来显式设置运行根，必须同时设置 `MOA_INPUTSPACE` 指向原输入目录，并核对所有分项覆盖。

移动前源目标设备号一致，无 SQLite -wal/-shm/-journal 文件；未发现可见项目写入者。
两个不可读的同用户进程经核实是 root 持有描述符的 sshd/(sd-pam) 登录辅助进程，不停止它们。
进程扫描不是全系统锁；后续迁移仍必须安排停写，不能假设这次检查永久有效。

移动前后全部目录项的设备号、inode、模式、大小、mtime 和链接目标 inode 一致，inputspace 元数据未变。
没有读取历史结果、日志或真实数据库正文。合成 SQLite 测试验证旧路径和新路径读写同一库，
并覆盖冲突拒绝、sidecar 拒绝及当前目录链接创建失败时恢复原位置。
实际记录见 `temporary_script/organization/runtime_move_20260911.json`。

移动脚本默认仅预览，源已变成软链接或目标存在时拒绝重复执行；多目录操作不是跨目录事务。
若中途失败，保留已完成的目录与兼容链接，人工核对状态后处理，不能覆盖重跑或擅自清理。

## 职责位置

- `web_frontend/backend/session_repository.py`：SQLite 及会话持久化操作；路由保留兼容调用入口。
- `web_frontend/backend/request_models.py`：请求模型；`webapp.py` 继续导出原有模型名。
- `web_frontend/backend/session_storage.py`：配置目录、存储标识与旧位置定位。
- `src/runtime_migration.py`：显式迁移工具，不在服务启动或会话读取时执行。
