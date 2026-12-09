"""兼容别名：``src.tools.XCMS`` → ``src.tools.ms_preprocessing.xcms``。

XCMS 平台族的实现已迁至 ``src.tools.ms_preprocessing.xcms``（P03），算法只在
其中存在一份。本文件不再是实现，只把自身注册为同一模块对象：

    sys.modules["src.tools.XCMS"] is sys.modules["src.tools.ms_preprocessing.xcms"]

因此 ``from src.tools.XCMS import <symbol>``（含私有 helper 与 R 片段常量）、
``monkeypatch.setattr("src.tools.XCMS._get_rscript", ...)`` 以及包属性
``src.tools.XCMS`` 都指向同一个模块全局命名空间，与新路径完全等价。

不要在此文件中添加实现或转发包装函数（包装会创建第二份函数对象，破坏
monkeypatch 与 ``is`` 恒等）。新代码请直接从
``src.tools.ms_preprocessing.xcms`` 导入。
"""

import sys

from src.tools.ms_preprocessing import xcms as _xcms_implementation

# 用目标模块对象替换本模块的 sys.modules 条目。导入本模块的语句
# （``import src.tools.XCMS`` / ``from src.tools.XCMS import X``）在模块执行结束后
# 读取 sys.modules 中该键，从而绑定到目标模块对象。
sys.modules[__name__] = _xcms_implementation
