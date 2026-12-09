# src/tools/OpenMS.py
# OpenMS 软件平台族 —— 遗留导入路径（兼容别名，非实现）。
#
# 业务实现唯一位于 ``src.tools.ms_preprocessing.openms``（M15 拆分迁移；D-11 / FR-S.3：
# 注册名、参数签名、工具描述、_TOOL_CATEGORY_MAP、PIPELINE_TEMPLATE 引用、输出目录
# 规范全部不变；族内共享 OpenMS 可执行文件探测封装 _resolve_openms_binary，FR-S.5）。
#
# 模块身份契约（P03）：把本模块的 sys.modules 条目改为实现模块对象本身，因此
#   from src.tools import OpenMS              -> 实现模块对象
#   import src.tools.OpenMS                   -> 实现模块对象
#   import src.tools.ms_preprocessing.openms  -> 同一个模块对象（``is`` 为真）
# 公开名与私有名（含 _extract_peaks_from_mzml 等）全部由实现模块提供，不再有独立的
# 副本命名空间；对旧路径的 monkeypatch（例如 OpenMS.subprocess.run 或私有 helper）
# 写入的就是实现模块的命名空间，_impl 函数在其函数 globals 中会看到补丁。
#
# 本文件不含实现、占位定义或名字拷贝；只注册别名。模块自身的 __name__ 也会随
# 别名更新（实现模块 __name__ 记为 ``src.tools.OpenMS``），以保证两种导入顺序下
# ``sys.modules["src.tools.OpenMS"]`` 与 ``src.tools.OpenMS`` 属性是同一对象。
import sys

from .ms_preprocessing import openms as _openms_impl

sys.modules[__name__] = _openms_impl
if getattr(_openms_impl, "__name__", None) == "src.tools.ms_preprocessing.openms":
    _openms_impl.__name__ = __name__

del _openms_impl
