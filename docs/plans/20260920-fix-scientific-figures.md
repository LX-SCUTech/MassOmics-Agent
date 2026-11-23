# 通用科研作图实施与验收

授权：用户已要求执行并至少两次真实main.py完整成功。设计见../design/scientific-figures-design.md。

1. [x] 完善A作图意图/参考面板传递，C合并与遗漏反馈。
2. [x] 通用数据视图（真实HCA、注释丰度、网络分类）及渲染器。
3. [x] 注册/报告/真实完成状态接入，局部与真实数据验证。
4. [x] 第一次main真实完整成功、LC-MS全部面板人工核查。
5. [ ] 第二次main真实完整成功、同源码与完整日志/图/PDF核查。

产物与委派链：temporary_script/scientific_figures_20260920/。不修改.env/CI、不提交推送、不删除失败证据。测试红与执行者质检分开，先定位修复再决定重测。

## 当前验证证据

- 渲染器35项通过，主Agent实际查看真实合成热图布局/网络结构与节点映射。
- 规划与既有接口53项通过；数据视图13项通过。相关完整回归155项通过（有重叠，不累加）。
- 真实既有B产物经新C：7类图全部rendered，15样本HCA、5候选特征热图、1230节点/1244边真实结构网络，13页PDF，stderr空。run d20ef556-1e2c-41dc-84bd-0dd7a60ab3b5。
- 两次新main已启动：3bcccf96-f75a-4ecb-afee-e17f60ec8347、692f66d2-f434-4579-b486-90c3f8b7e461，待终态与独立面板验证。
- 外部数据视图多次交付不符合真实契约、修正会话过期，主Agent最终接手并验证；详见execution_ledger.json。

两次初始main未计入：第2次A要求注释图却漏library_matching，转换中主Agent停止；第1次仍规划，固定源码前同停，两者SIGTERM/cleanup confirmed。新增通用图数据依赖反馈让A自行选注释工具，不硬插步骤；156回归通过。新main 18d4a031-fa83-4992-b2ff-43c3ef8b3f2a / dcad3e45-e5be-48de-a8c8-b1a21159d6c2 已启动。

恢复运行后发现模型内部改写plan.goal（stdin始终为用户原文），现已固定目标原文，限制另列；并修通用图组合类型和模型初步not_applicable被明确执行计划覆盖的衔接。57相关回归通过。当前两次正式main：ab283d46-5d2f-4290-b5f8-cc3329d08453 / 96bc5ffe-57ba-4a39-bd7d-e592f69f938f。第一份落盘计划已逐字核验目标。

第一次完整有效验收：ab283d46-5d2f-4290-b5f8-cc3329d08453 / run_20260920_171500，exit0、B7/7、C7图未完成0、21页PDF、goal原文一致。独立核验fbfec7ba-a21b-4562-975f-7277e2a8542b通过，见verification_main_success1.json。其后只新增参考提取复核和“有来源步骤的网络请求覆盖暂定blocked”分支；本次七类全部本已applicable，未走改动分支，证据保留有效。文献RAG既有manifest_corrupt回退单独披露。
