# src/tools/MZmine.py
# MZmine 平台族 —— 遗留导入路径（兼容别名，非实现）。
#
# 业务实现唯一位于 ``src.tools.ms_preprocessing.mzmine``（M15 软件脚本拆分层，
# FR-S.1/S.3，D-11：注册面——注册名/参数/描述/类别/输出目录规范——全部不变，仅迁移
# 实现代码位置；族内共享 MZmine 可执行/jar 定位封装 _resolve_mzmine_binary，FR-S.5）。
#
# 模块身份契约（P03）：把本模块的 sys.modules 条目改为实现模块对象本身，因此
#   from src.tools import MZmine              -> 实现模块对象
#   import src.tools.MZmine                   -> 实现模块对象
#   import src.tools.ms_preprocessing.mzmine  -> 同一个模块对象（``is`` 为真）
# 公开名与私有名（含 _resolve_mzmine_binary 等）全部由实现模块提供，不再有独立的
# 副本命名空间；对旧路径的 monkeypatch（例如 mzmine_mod._resolve_mzmine_binary）
# 写入的就是实现模块的全局命名空间，_impl 函数在其函数 globals 中会看到补丁。
#
# 本文件不含实现、占位定义或名字拷贝；只注册别名。模块自身的 __name__ 也会随
# 别名更新（实现模块 __name__ 记为 ``src.tools.MZmine``），以保证两种导入顺序下
# ``sys.modules["src.tools.MZmine"]`` 与 ``src.tools.MZmine`` 属性是同一对象。
import sys

from .ms_preprocessing import mzmine as _mzmine_impl

sys.modules[__name__] = _mzmine_impl
if getattr(_mzmine_impl, "__name__", None) == "src.tools.ms_preprocessing.mzmine":
    _mzmine_impl.__name__ = __name__

del _mzmine_impl
