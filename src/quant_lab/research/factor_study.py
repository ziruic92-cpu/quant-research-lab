"""Bounded factor diagnostics and an append-only record of every attempted study."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

from quant_lab.analysis.ic import daily_information_coefficient
from quant_lab.data.reliability import canonical_json, git_state, sha256_bytes, source_tree_hash, write_json
from quant_lab.factors.registry import compute_factor


SPLITS = {'development': ('2018-01-01', '2021-12-31'),
          'validation': ('2022-01-01', '2023-12-31')}


def evaluate_factor(panel: pd.DataFrame, factor: str, parameters: dict, split: str,
                    horizons=(1, 5, 10, 20), quantiles=3) -> dict:
    if split not in SPLITS:
        raise ValueError('Holdout is locked')
    if quantiles < 2 or not horizons or any(not isinstance(h, int) or h < 1 for h in horizons):
        raise ValueError('invalid horizons or quantile count')
    start, end = map(pd.Timestamp, SPLITS[split])
    raw = panel.copy()
    raw['date'] = pd.to_datetime(raw.date, errors='raise')
    # Truncate before feature computation AND label generation, not after evaluation.
    raw = raw.loc[raw.date <= end].copy()
    if raw.empty or raw.date.isna().any() or raw.symbol.isna().any():
        raise ValueError('empty/invalid factor input')
    if not np.isfinite(raw.adj_close).all() or (raw.adj_close <= 0).any():
        raise ValueError('invalid factor prices')
    computed = compute_factor(raw, factor, parameters)
    sample = computed.loc[computed.date >= start].copy()
    if sample.empty:
        raise ValueError('empty evaluation sample')
    coverage = sample.groupby('date')[factor].agg(total='size', valid='count')
    coverage['coverage'] = coverage.valid / coverage.total
    coverage['missing_rate'] = 1 - coverage.coverage
    distribution = sample.groupby('date')[factor].describe(percentiles=[.01, .05, .5, .95, .99]).reset_index()
    available = sample.loc[sample[factor].notna()].sort_values(['date', 'symbol']).copy()
    # Group assignment must never condition on the existence or value of future labels.
    ranks = available.groupby('date')[factor].rank(method='average', pct=True)
    available['quantile'] = np.ceil(ranks * quantiles).clip(1, quantiles).astype(int)
    assignments = available[['date', 'symbol', 'quantile']]
    turnover = []
    previous = set()
    for d, g in available.groupby('date', sort=True):
        selected = set(g.loc[g['quantile'] == quantiles, 'symbol'])
        turnover.append({'date': d, 'top_group_membership_turnover':
                         len(selected - previous) / max(len(selected), 1)})
        previous = selected
    prices = raw.pivot(index='date', columns='symbol', values='adj_close').sort_index()
    report = {'coverage': coverage.reset_index(), 'distribution': distribution,
              'assignments': assignments, 'turnover': pd.DataFrame(turnover), 'horizons': {}}
    for horizon in horizons:
        # Shared market-session grid: suspension gaps must not change label horizons.
        labels = prices.shift(-horizon).div(prices) - 1
        label_frame = labels.rename_axis(index='date', columns='symbol').stack().rename('label').reset_index()
        joined = available.merge(label_frame, on=['date', 'symbol'], how='left', validate='one_to_one')
        ic = daily_information_coefficient(joined, factor, 'label', method='pearson')
        rank_ic = daily_information_coefficient(joined, factor, 'label', method='spearman')
        quantile_returns = joined.groupby(['date', 'quantile']).label.agg(mean='mean', observed='count', assigned='size').reset_index()
        quantile_returns.loc[quantile_returns.observed != quantile_returns.assigned, 'mean'] = np.nan
        table = quantile_returns.pivot(index='date', columns='quantile', values='mean').reindex(columns=range(1, quantiles + 1))
        spread = (table[quantiles] - table[1]).rename('gross_label_spread').reset_index()
        means = table.mean()
        valid = rank_ic.ic.dropna()
        # Descriptive ICIR only. Overlapping horizon t-stat is deliberately not reported.
        nonoverlap_dates = set(prices.index[prices.index >= start][::horizon])
        nonoverlap = rank_ic.loc[rank_ic.date.isin(nonoverlap_dates)]
        summary = {'horizon_sessions': horizon, 'label_start': 't_close', 'label_end': 't+h_close',
            'tradeable_return': False, 'rank_ic_mean': float(valid.mean()), 'rank_ic_std': float(valid.std()),
            'icir_unannualized': float(valid.mean() / valid.std()) if valid.std() > 0 else None,
            'nonoverlap_rank_ic_mean': float(nonoverlap.ic.mean()), 'rank_ic_days': len(valid),
            'unavailable_labels': int(joined.label.isna().sum()),
            'monotonicity_spearman': float(pd.Series(range(1, quantiles + 1)).corr(means.reset_index(drop=True), method='spearman')),
            'inference': 'DESCRIPTIVE_ONLY; no IID t-stat; overlapping windows are not independent trials'}
        report['horizons'][str(horizon)] = {'ic': ic, 'rank_ic': rank_ic,
            'nonoverlap_rank_ic': nonoverlap, 'quantile_returns': quantile_returns, 'spread': spread, 'summary': summary}
    return report


def run_factor_study(panel, factor, parameters, split, *, output_root: Path,
                     project_root: Path, dataset_hash: str, validation_budget=10):
    if split not in SPLITS:
        raise ValueError('Holdout is locked')
    root = Path(output_root)
    root.mkdir(parents=True, exist_ok=True)
    run_id = uuid4().hex
    experiment = {'factor': factor, 'parameters': parameters, 'split': split, 'dataset_hash': dataset_hash,
                  'source_tree_hash': source_tree_hash(project_root), 'git': git_state(project_root)}
    db = sqlite3.connect(root / 'experiments.sqlite')
    try:
        db.execute('CREATE TABLE IF NOT EXISTS attempts (id TEXT PRIMARY KEY, created TEXT, split TEXT, identity TEXT, config TEXT, status TEXT, error TEXT)')
        db.execute('BEGIN IMMEDIATE')
        count = db.execute("SELECT count(*) FROM attempts WHERE split='validation'").fetchone()[0]
        if split == 'validation' and count >= validation_budget:
            raise ValueError('validation attempt budget exhausted; do not reset registry to continue tuning')
        db.execute('INSERT INTO attempts VALUES (?, ?, ?, ?, ?, ?, ?)',
            (run_id, datetime.now(timezone.utc).isoformat(), split, sha256_bytes(canonical_json(experiment)),
             json.dumps(experiment), 'RUNNING', None))
        db.commit()
        destination = root / run_id
        destination.mkdir()
        write_json(destination / 'experiment.json', experiment)
        try:
            report = evaluate_factor(panel, factor, parameters, split)
            for key in ('coverage', 'distribution', 'assignments', 'turnover'):
                report[key].to_csv(destination / f'{key}.csv', index=False)
            for horizon, tables in report['horizons'].items():
                for key, value in tables.items():
                    if isinstance(value, pd.DataFrame):
                        value.to_csv(destination / f'{horizon}d_{key}.csv', index=False)
                    else:
                        write_json(destination / f'{horizon}d_{key}.json', value)
            write_json(destination / 'final_gate.json', {'status': 'RESEARCH_DIAGNOSTICS_COMPLETE',
                'holdout': 'LOCKED', 'strategy_validated': False})
            db.execute('UPDATE attempts SET status=? WHERE id=?', ('SUCCESS', run_id))
        except Exception as exc:
            db.execute('UPDATE attempts SET status=?, error=? WHERE id=?', ('FAILED', type(exc).__name__, run_id))
            write_json(destination / 'final_gate.json', {'status': 'FAILED', 'error_type': type(exc).__name__})
            raise
        finally:
            db.commit()
        return destination
    finally:
        db.close()
