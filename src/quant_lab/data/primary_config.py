from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from quant_lab.data.symbols import SymbolMapper


@dataclass(frozen=True)
class PrimaryDataConfig:
    name: str
    symbols: tuple[str, ...]
    start_date: str
    end_date: str
    primary_provider: str
    validator_provider: str
    optional_cross_checks: tuple[str, ...]
    token_env_var: str
    sample_size: int
    absolute_tolerance: float | None
    relative_tolerance: float | None
    rounding_policy: str
    raw_root: str
    processed_root: str
    run_root: str
    tmp_root: str
    schema_version: str = "3.0"

    def __post_init__(self) -> None:
        if self.primary_provider != "tushare" or self.validator_provider != "tdxquant":
            raise ValueError("Phase 1B requires primary=tushare and validator=tdxquant")
        if self.token_env_var != "TUSHARE_TOKEN":
            raise ValueError("Tushare credential must use TUSHARE_TOKEN")
        if self.sample_size < 2:
            raise ValueError("tdxquant_sample_size must be >= 2")
        for symbol in self.symbols:
            SymbolMapper.to_tushare(symbol)
        if self.start_date > self.end_date:
            raise ValueError("start_date must be <= end_date")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "PrimaryDataConfig":
        dataset = value["dataset"]
        providers = value["providers"]
        validation = value["validation"]
        paths = value["paths"]
        if value.get("fallback_policy", {}).get("automatic_fallback") is not False:
            raise ValueError("automatic_fallback must be false")
        return cls(
            name=dataset["name"], symbols=tuple(dataset["symbols"]),
            start_date=dataset["start_date"], end_date=dataset["end_date"],
            primary_provider=providers["primary"], validator_provider=providers["validator"],
            optional_cross_checks=tuple(providers.get("optional_cross_checks", [])),
            token_env_var=value["tushare"]["token_env_var"],
            sample_size=int(validation["tdxquant_sample_size"]),
            absolute_tolerance=validation.get("absolute_tolerance"),
            relative_tolerance=validation.get("relative_tolerance"),
            rounding_policy=validation["rounding_policy"],
            raw_root=paths["raw_root"], processed_root=paths["processed_root"],
            run_root=paths["run_root"], tmp_root=paths["tmp_root"],
            schema_version=str(value.get("schema_version", "3.0")),
        )


def load_primary_data_config(path: str | Path) -> PrimaryDataConfig:
    with Path(path).open("r", encoding="utf-8") as file:
        return PrimaryDataConfig.from_dict(json.load(file))
