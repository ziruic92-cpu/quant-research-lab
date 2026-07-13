from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load_config(path: str | Path) -> dict[str, Any]:
    """Load a JSON config file without introducing a YAML dependency."""

    config_path = Path(path)
    if config_path.suffix.lower() != ".json":
        raise ValueError("only .json config files are supported by load_config")
    with config_path.open("r", encoding="utf-8") as file:
        return json.load(file)
