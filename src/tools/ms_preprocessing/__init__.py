"""质谱数据预处理工具族（MS preprocessing）。

当前模块：
    - ``xcms``：XCMS 软件平台族实现（centWave 预处理 / obiwarp RT 对齐 /
      loess-peakgroups RT 对齐 / 特征表 loess 对齐）。

本包内模块按需显式导入，不在此聚合符号，以免在导入包时触发未使用的重量级依赖。
旧的 ``src.tools.XCMS`` 路径保留为指向 ``src.tools.ms_preprocessing.xcms`` 的
兼容别名（同一模块对象）。

另有 ``msdial`` 命令行与结果导入入口，以及 Compound Discoverer、Progenesis QI、
MetaboScape 的显式结果表导入入口。后四类入口的结果导入不代表由 MOA 执行对应软件；
其中三个商业平台只接受用户导出的表格。
"""
