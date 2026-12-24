"""质谱数据预处理工具族（MS preprocessing）。

当前模块：
    - ``xcms``：XCMS 软件平台族实现（centWave 预处理 / obiwarp RT 对齐 /
      loess-peakgroups RT 对齐 / 特征表 loess 对齐）。
    - ``mzmine``、``openms``：MZmine 和 OpenMS 预处理。
    - ``diagnostics``：原始信号诊断与来源谱图调查。

本包内模块按需显式导入，不在此聚合符号，以免在导入包时触发未使用的重量级依赖。
正式流程直接导入本包下的实现模块，旧顶层转接文件已迁出。
"""
