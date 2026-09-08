from __future__ import annotations

import ast
from pathlib import Path


FORBIDDEN_DECISION_NAMES = {
    "next_open_available",
    "next_day_volume",
    "next_day_amount",
    "next_day_suspension",
    "future_return",
}


def _attribute_name(node: ast.AST) -> str | None:
    return node.attr if isinstance(node, ast.Attribute) else None


def _negative_number(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and isinstance(node.operand.value, (int, float))
    )


def scan_source(source: str, filename: str = "<memory>") -> list[dict[str, object]]:
    """Return decision-path look-ahead findings from Python source."""

    tree = ast.parse(source, filename=filename)
    findings: list[dict[str, object]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in FORBIDDEN_DECISION_NAMES:
            findings.append({"file": filename, "line": node.lineno, "rule": "FORBIDDEN_FUTURE_NAME", "value": node.id})
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            for name in FORBIDDEN_DECISION_NAMES:
                if name in node.value:
                    findings.append({"file": filename, "line": node.lineno, "rule": "FORBIDDEN_FUTURE_NAME", "value": name})
        if isinstance(node, ast.Call):
            method = _attribute_name(node.func)
            shift_args = list(node.args[:1]) + [k.value for k in node.keywords if k.arg == "periods"]
            if method == "shift" and any(_negative_number(value) for value in shift_args):
                findings.append({"file": filename, "line": node.lineno, "rule": "NEGATIVE_SHIFT", "value": "shift"})
            if method in {"bfill", "backfill"}:
                findings.append({"file": filename, "line": node.lineno, "rule": "BACKWARD_FILL", "value": method})
            keywords = {k.arg: k.value.value for k in node.keywords if isinstance(k.value, ast.Constant)}
            if method == "fillna" and keywords.get("method") in {"bfill", "backfill"}:
                findings.append({"file": filename, "line": node.lineno, "rule": "BACKWARD_FILL", "value": "fillna"})
            if method == "rolling" and keywords.get("center") is True:
                findings.append({"file": filename, "line": node.lineno, "rule": "CENTERED_WINDOW", "value": "rolling"})
            if method == "merge_asof" and keywords.get("direction") in {"forward", "nearest"}:
                findings.append({"file": filename, "line": node.lineno, "rule": "FUTURE_ASOF", "value": "merge_asof"})
    unique = {(str(item["file"]), int(item["line"]), str(item["rule"]), str(item["value"])): item for item in findings}
    return [unique[key] for key in sorted(unique)]


def scan_strategy_paths(project_root: str | Path) -> dict[str, object]:
    """Scan only modules that can affect Phase 3B decisions."""

    root = Path(project_root)
    relative_paths = [
        Path("src/quant_lab/research/features.py"),
        Path("src/quant_lab/research/eligibility.py"),
        Path("src/quant_lab/research/rebalance.py"),
        Path("src/quant_lab/research/simple_strategies.py"),
        Path("src/quant_lab/strategies/etf_momentum_trend.py"),
    ]
    findings: list[dict[str, object]] = []
    for relative in relative_paths:
        path = root / relative
        findings.extend(scan_source(path.read_text(encoding="utf-8"), relative.as_posix()))
    return {
        "status": "PASSED" if not findings else "FAILED",
        "files_scanned": [path.as_posix() for path in relative_paths],
        "finding_count": len(findings),
        "findings": findings,
        "allowed_future_usage": ["research/diagnostics.py forward returns are post-decision evaluation only"],
    }
