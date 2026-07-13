from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant_lab.data.validation import validate_price_panel


def load_price_panel_csv(path: str | Path, date_col: str = "date") -> pd.DataFrame:
    """Load a standard price panel from CSV and validate it."""

    csv_path = Path(path)
    if not csv_path.exists():
        raise FileNotFoundError(f"CSV file does not exist: {csv_path}")
    panel = pd.read_csv(csv_path)
    panel.columns = [str(col).strip().lower() for col in panel.columns]
    date_col = date_col.lower()
    if date_col != "date":
        if date_col not in panel.columns:
            raise ValueError(f"date_col '{date_col}' not found in CSV columns")
        panel = panel.rename(columns={date_col: "date"})
    panel["date"] = pd.to_datetime(panel["date"])
    panel = panel.sort_values(["date", "symbol"]).reset_index(drop=True)
    validate_price_panel(panel)
    return panel


def save_price_panel_csv(panel: pd.DataFrame, path: str | Path) -> None:
    """Validate and save a standard price panel to CSV."""

    validate_price_panel(panel)
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    out = panel.sort_values(["date", "symbol"]).copy()
    out.to_csv(output_path, index=False)
