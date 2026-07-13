"""Probe the official local TdxQuant bridge without touching primary data."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_TDXQUANT_PATH = Path(r"D:\tdxquant\PYPlugins\user")


def _processes() -> list[dict[str, Any]]:
    try:
        import psutil
    except ImportError:
        return []

    rows = []
    for process in psutil.process_iter(["pid", "name", "exe"]):
        name = process.info.get("name") or ""
        if "tdx" in name.lower():
            rows.append(process.info)
    return rows


def _resolve_module_path(explicit_path: str | None) -> tuple[Path | None, str, list[str]]:
    candidates: list[tuple[str, Path]] = []
    if explicit_path:
        candidates.append(("command_line", Path(explicit_path)))
    env_path = os.getenv("TDXQUANT_PYTHON_PATH")
    if env_path and env_path != explicit_path:
        candidates.append(("environment", Path(env_path)))
    candidates.append(("default", DEFAULT_TDXQUANT_PATH))
    for root in (Path("D:/"), Path("C:/")):
        if not root.exists():
            continue
        for install in root.glob("*tdx*"):
            candidates.append(("auto_search", install / "PYPlugins" / "user"))

    searched: list[str] = []
    for source, candidate in candidates:
        resolved = candidate.expanduser().resolve()
        if str(resolved) in searched:
            continue
        searched.append(str(resolved))
        if (resolved / "tqcenter.py").is_file():
            return resolved, source, searched
    return None, "not_found", searched


def _summarize(value: Any) -> dict[str, Any]:
    summary: dict[str, Any] = {"return_type": type(value).__name__}
    if hasattr(value, "keys"):
        summary["fields"] = [str(key) for key in value.keys()]
        shapes = {
            str(key): list(item.shape)
            for key, item in value.items()
            if hasattr(item, "shape")
        }
        summary["shapes"] = shapes
        summary["row_count"] = max((shape[0] for shape in shapes.values()), default=0)
        summary["null_cells"] = sum(
            int(item.isna().sum().sum())
            for item in value.values()
            if hasattr(item, "isna")
        )
        indexes = [item.index for item in value.values() if hasattr(item, "index") and len(item)]
        if indexes:
            summary["date_min"] = str(min(index.min() for index in indexes))
            summary["date_max"] = str(max(index.max() for index in indexes))
    if hasattr(value, "shape"):
        summary["shape"] = list(value.shape)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--python-path",
        default=None,
        help="Official <Tdx install>/PYPlugins/user directory",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--probe-market-data", action="store_true")
    args = parser.parse_args()

    official_path, path_source, searched_paths = _resolve_module_path(args.python_path)
    processes = _processes()
    client_processes = [
        row for row in processes if Path(str(row.get("exe") or "")).name.lower() == "tdxw.exe"
    ]

    result: dict[str, Any] = {
        "status": "NOT_AVAILABLE",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "working_directory": str(Path.cwd()),
        "python_executable": sys.executable,
        "python_version": sys.version,
        "python_architecture_bits": 64 if sys.maxsize > 2**32 else 32,
        "module_search_path": None if official_path is None else str(official_path),
        "module_path_source": path_source,
        "searched_paths": searched_paths,
        "tqcenter_file": None if official_path is None else str(official_path / "tqcenter.py"),
        "tdx_processes": processes,
        "client_process_path": client_processes[0].get("exe") if client_processes else None,
        "client_process_pid": client_processes[0].get("pid") if client_processes else None,
        "client_login_status": "NOT_DETECTABLE_FROM_PROCESS",
        "import_status": "NOT_RUN",
        "initialize_status": "NOT_RUN",
        "failure_stage": None,
    }

    if official_path is not None:
        sys.path.insert(0, str(official_path))

    spec = importlib.util.find_spec("tqcenter")
    result["import_spec"] = None if spec is None else str(spec.origin)
    result["imported_module_file"] = None
    if spec is None:
        result["failure_stage"] = "import_discovery"
        result["reason"] = (
            "official tqcenter module was not found in command-line, environment, "
            "default, or auto-searched paths"
        )
    else:
        try:
            from tqcenter import tq
            import tqcenter

            result["import_status"] = "PASS"
            result["imported_module_file"] = str(Path(tqcenter.__file__).resolve())
            result["failure_stage"] = "initialize"
            init_value = tq.initialize(__file__)
            result["initialize_result"] = repr(init_value)
            if isinstance(init_value, dict) and str(init_value.get("ErrorId", "0")) != "0":
                raise RuntimeError(str(init_value.get("Msg") or init_value))
            result["initialize_status"] = "PASS"
            if args.probe_market_data:
                result["failure_stage"] = "market_data_probe"
                for dividend_type in ("none", "front"):
                    value = tq.get_market_data(
                        field_list=["Open", "High", "Low", "Close"],
                        stock_list=["510300.SH"],
                        start_time="20240102",
                        end_time="20240110",
                        count=-1,
                        dividend_type=dividend_type,
                        period="1d",
                        fill_data=False,
                    )
                    request_summary = _summarize(value)
                    result[f"{dividend_type}_request"] = request_summary
                    if request_summary.get("row_count", 0) == 0:
                        raise RuntimeError(
                            f"TdxQuant {dividend_type} request returned no rows for "
                            "510300.SH in 20240102..20240110; download local daily data first"
                        )
            result["status"] = "PASS"
            result["reason"] = None
            result["failure_stage"] = None
        except Exception as exc:  # The external client controls exception types.
            result["exception_type"] = type(exc).__name__
            result["exception_message"] = str(exc)
            result["traceback"] = traceback.format_exc()
            result["reason"] = f"{type(exc).__name__}: {exc}"

    exit_code = 0 if result["status"] == "PASS" else 2
    result["exit_code"] = exit_code
    rendered = json.dumps(result, ensure_ascii=False, indent=2, default=str)
    print(rendered)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n", encoding="utf-8")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
