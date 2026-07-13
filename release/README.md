# Release 说明

当前版本目录：[v1.1.0-audited](v1.1.0-audited/manifest.json)。clean-environment 验收结果见 [verification.json](v1.1.0-audited/verification.json)。

`manifest.json` 保存：

- package、engine、dataset 和 experiment 身份；
- Phase 1B identity manifest 与 Phase 3A freeze record；
- 进入 Git 的小型审计证据 SHA-256；
- 仅在本机保存的数据集与冻结实验 manifest SHA-256；
- 数据、输出和第三方材料的 Git 分发策略。

重新生成清单需要本地冻结数据和实验输出：

```powershell
$env:PYTHONPATH = "$PWD\src"
python scripts\build_release_manifest.py
```

清单不得通过修改期望 hash 来迁就变化。任何身份变化都必须建立新版本，并保留旧版本只读。
