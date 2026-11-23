# MOA完整流程测试说明

> 定位：都匀毛尖专项实验说明，非通用回归测试。脚本依赖指定原始数据、外部参考资料和模型服务，会产生新运行结果；正文中的预期结果不代表当前实现已通过验证。所有命令从项目根目录执行；默认回归测试见 [文档导航](../README.md)。

## 运行测试

```bash
cd /data2/luxiang/MOA_complete
./temporary_script/experiments/duyun_pipeline/test_full_pipeline.sh
```

## 测试内容

1. **运行Agent A生成计划**（3-5分钟）
2. **分析关键指标**：
   - applied_skill是否设置
   - 工具选择是否符合Skill
   - library_matching步骤是否存在
   - reference_path是否注入
   - Skill参数数量

## 预期结果

### 理想情况（修复成功）
```
1. applied_skill: duyun-maojian-lcms-fochx-2026 ✓
2. 工具选择:
   feature_detection: ['peak_detection_mzmine_adap'] ✓
   library_matching: ['library_match_cosine'] ✓
3. library_matching步骤: 存在 ✓
   ✓ reference_path已注入
4. Skill参数数量: 13+
5. 修复成功率: 100%
```

### 部分改善（修复部分生效）
```
1. applied_skill: None ✗
2. 工具选择:
   feature_detection: ['data_preprocessing_xcms'] ✗
   library_matching: (步骤不存在) ✗
3. library_matching步骤: 缺失 ✗
4. Skill参数数量: 12
5. 修复成功率: 25%
```

## 问题诊断

脚本会自动诊断问题：
- 如果applied_skill=None：chromadb检索失败或Skill未被采纳
- 如果使用XCMS：LLM未遵守Skill工具优先级
- 如果缺少library_matching：LLM省略了此步骤

## 后续步骤

根据测试结果：
- 成功率≥75%：继续运行Agent B执行完整流程
- 成功率50-75%：部分改善，需要进一步调整
- 成功率<50%：修复未生效，需要采用备选方案
