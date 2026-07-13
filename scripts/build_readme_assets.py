from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import PercentFormatter


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "artifacts/audit/phase4a/final/final_gate.json"
TARGET = ROOT / "docs/assets/phase4a-performance-summary.png"


def main() -> None:
    payload = json.loads(SOURCE.read_text(encoding="utf-8"))
    performance = payload["performance"]
    splits = ["development", "validation"]
    labels = ["Development\n2018-2021", "Validation\n2022-2023"]

    strategy = [performance[name]["total_return"] for name in splits]
    primary = [performance[name]["benchmark_return"] for name in splits]
    secondary = [performance[name]["secondary_return"] for name in splits]
    drawdown = [abs(performance[name]["maximum_drawdown"]) for name in splits]
    volatility = [performance[name]["annual_volatility"] for name in splits]

    plt.rcParams.update({"font.size": 10, "axes.titleweight": "bold"})
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.8), dpi=160)
    fig.patch.set_facecolor("white")

    x = np.arange(len(labels))
    width = 0.24
    axes[0].bar(x - width, strategy, width, label="Strategy", color="#007A78")
    axes[0].bar(x, primary, width, label="510300 benchmark", color="#D98E04")
    axes[0].bar(x + width, secondary, width, label="Dynamic equal weight", color="#3465A4")
    axes[0].axhline(0, color="#333333", linewidth=0.8)
    axes[0].set_title("Cost-aware total return", pad=42)
    axes[0].set_xticks(x, labels)
    axes[0].yaxis.set_major_formatter(PercentFormatter(1.0))
    axes[0].grid(axis="y", alpha=0.2)
    axes[0].legend(
        frameon=False,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.13),
        ncol=3,
        fontsize=9,
    )

    axes[1].bar(x - width / 2, drawdown, width, label="Max drawdown", color="#B7472A")
    axes[1].bar(x + width / 2, volatility, width, label="Annual volatility", color="#5B6573")
    axes[1].set_title("Risk diagnostics", pad=42)
    axes[1].set_xticks(x, labels)
    axes[1].yaxis.set_major_formatter(PercentFormatter(1.0))
    axes[1].grid(axis="y", alpha=0.2)
    axes[1].legend(
        frameon=False,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.13),
        ncol=2,
        fontsize=9,
    )

    fig.suptitle("ETF Momentum + Trend Baseline | Phase 4A audited", fontsize=14, fontweight="bold")
    fig.text(
        0.5,
        0.01,
        "Engineering gate: PASSED   |   Research conclusion: BASELINE NOT SUPPORTED   |   Holdout: LOCKED",
        ha="center",
        color="#333333",
        fontsize=9,
    )
    fig.tight_layout(rect=(0, 0.05, 1, 0.88))
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(TARGET, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"asset={TARGET}")


if __name__ == "__main__":
    main()
