# 依赖冻结

`requirements-lock-py312.txt` 是 `v1.1.0-audited` 在 Python 3.12 干净虚拟环境中安装 `.[dev]` 后生成的完整 `pip freeze`。

普通安装优先使用 `pyproject.toml`：

```powershell
python -m pip install -e ".[dev]"
```

严格复现发布环境：

```powershell
python -m pip install -r requirements\requirements-lock-py312.txt
python -m pip install --no-deps -e .
```

`data` extra 涉及会更新的第三方数据客户端，版本范围由 `pyproject.toml` 管理；TdxQuant 的 `tqcenter` 是独立本地组件，不属于 PyPI 核心依赖。
