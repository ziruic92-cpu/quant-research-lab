# 数据目录

本目录只保存本机数据，不把正式行情、供应商快照或 processed dataset 提交到 Git。

```text
data/
├── raw/          # 原始供应商响应，只读
├── processed/    # Phase 1B 标准化数据
├── research/     # Phase 3A 长历史研究数据
├── runs/         # 数据任务运行记录
└── tmp/          # 原子构建临时目录
```

冻结的 Phase 3A 数据身份：

- Dataset ID：`38cc7be1392c33c1`
- Content hash：`38cc7be1392c33c1eb551e83c705ebf663f91da5464149e81fba192b9a36d45e`

Git 中只保存数据配置、证据摘要、hash，以及用于 clean-environment 身份测试的 Phase 1B `manifest.json`；不保存其中引用的价格面板、质量报告或 lineage。完整数据需要通过 Tushare 重新构建，或使用项目所有者保存的本地 raw snapshot 离线重建。不得修改已有 raw snapshot。
