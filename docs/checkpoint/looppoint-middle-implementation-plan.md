# LoopPoint 中端修复与验收计划

日期：2026-11-15。前端算法由用户移植；本计划只修改中端和必要的调用接口。

## 设计决定

独立中端直接消费完整 region profile；filtered BBV/work 由前端定义，中端不重新选择 loop 或过滤代码。SimPoint 继续使用现有 3.2 binary，显式固定长度归一化权重（region 数占比），保存所有 region labels。另按 labels 汇总有效工作量，输出 work weight 和 multiplier；保留原始 SimPoint weight，避免混淆语义。默认 warmup 为前一 region，可配置为 0 或更多 region；本轮验证边界生成，不宣称 warmup 性能效果。

## 实施顺序

1. 先写失败测试：metadata 不重写 BBV；变长 region labels/weight/multiplier 核算；非法 labels、weight、representative 拒绝；warmup 参数。
2. 修复 metadata：require labels、严格 mapping，按 cluster work 计算 multiplier，记录两种 weight、cluster work/member 数量；写 metadata 时不写 BBV。
3. 新增独立中端 CLI：profile 校验、BBV/feature map、真实 SimPoint 调用、labels/metadata/TSV、hash/命令/退出码/版本来源 manifest、失败拒绝。
4. 原有 pipeline 调用独立中端，不改用户的 loop discovery/selection 算法；保留前端输出审计信息。
5. 验证：单元负向测试；真实 SimPoint 跑人工可核算的变长 profile；新生成自然结束 lock fixture profile 并运行中端；核对重复运行结果和输入 hash；可行时将新 targets 交给现有 GCPT backend 并恢复验证。
6. 更新中文设计和使用文档，分别记录中端验收、GCPT 功能验证和未执行的 EMU/性能评估。

## 验收条件

- 不需要 QEMU、NEMU_HOME 或旧 selector 即可用指定 SimPoint binary 处理中端输入。
- 聚类输入与归档 BBV 的字节 hash 一致，profile 原件不改动。
- labels 覆盖全部 region，代表点属于对应 cluster；SimPoint weight 与 region 数占比一致；work weight 和为 1，multiplier 可由 labels 和有效 work 复算。
- 不完整/非法 profile、缺失/损坏/错配聚类输出和非零 SimPoint 退出码明确失败，不产生成功 manifest。
- 真实 SimPoint 与 fixture 验收保存命令、hash、日志、耗时和结果；超时仅视为失败，不接受部分 profile。

## 实施记录

本计划第 1–4 项已实现，包含独立 CLI、BBV 不可变性、labels/weight 校验、cluster work multiplier、warmup 参数与共享 target alias。第 5 项已在人工变长 profile 和 owner-loop 范围受控的自然结束 lock fixture 验证真实 SimPoint、重复运行及全部 GCPT 恢复；原始宽范围 selector 的 marker 集差异保留为前端未通过证据。目标 EMU 的 warmup 效果和性能误差不在本轮功能验收内。最终结果及边界见 `looppoint-gem5-design.md` 第 7 节。
