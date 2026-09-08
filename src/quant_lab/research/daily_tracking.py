"""Authorized fixed-parameter tracking, separate from frozen research experiments."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant_lab.audit.metrics import audited_metrics
from quant_lab.audit.reference_ledger import reconcile_ledgers, replay_reference_ledger
from quant_lab.backtest.corporate_actions import load_event_book
from quant_lab.backtest.engine import AccountBacktestEngine
from quant_lab.data.reliability import (atomic_directory, canonical_json, sha256_bytes,
    sha256_file, source_tree_hash, verify_manifest_files, write_json)
from quant_lab.research.eligibility import evaluate_eligibility
from quant_lab.research.features import build_momentum_trend_features
from quant_lab.research.phase4a_experiment import (_account_config, _signals_from_targets,
    _signals_frame, _primary_benchmark_signals)
from quant_lab.research.rebalance import weekly_last_trading_dates
from quant_lab.strategies.etf_momentum_trend import rank_and_build_targets


def run_tracking(root: Path, dataset_path: Path, settings: dict) -> dict:
    if settings.get('authorization') != 'FIXED_PARAMETERS_LATEST_DATA':
        raise ValueError('daily tracking requires explicit latest-data authorization')
    config_path = root / settings['strategy_config']
    config = json.loads(config_path.read_text(encoding='utf-8'))
    if sha256_file(config_path) != settings['strategy_config_sha256']:
        raise ValueError('fixed strategy configuration changed; review before tracking')
    manifest = json.loads((dataset_path / 'manifest.json').read_text(encoding='utf-8'))
    verify_manifest_files(dataset_path, manifest)
    panel = pd.read_csv(dataset_path / 'price_panel.csv', parse_dates=['date'], dtype={'symbol': str})
    start, end = manifest['start_date'], manifest['end_date']
    if panel.date.max() != pd.Timestamp(end):
        raise ValueError('tracking dataset end does not match actual prices')
    book_path = root / config['corporate_action_event_book']
    from quant_lab.data.daily_events import tracking_events
    events = tracking_events(root, book_path, panel)
    event_rows = [e.to_dict() for e in events]
    identity = {'dataset_hash': manifest['content_hash'], 'config_hash': sha256_file(config_path),
        'source_hash': source_tree_hash(root), 'event_book_hash': sha256_bytes(canonical_json(event_rows)),
        'purpose': 'DAILY_TRACKING_NOT_UNSEEN_HOLDOUT', 'start_date': start, 'end_date': end}
    digest = sha256_bytes(canonical_json(identity))
    target = root / 'outputs' / 'daily_tracking' / digest[:16]
    if (target / '_SUCCESS').exists():
        verify_manifest_files(target, json.loads((target / 'manifest.json').read_text(encoding='utf-8')))
        return {'status': 'CACHED', 'output_dir': str(target), **identity}
    features = build_momentum_trend_features(panel, **{key: config[key] for key in
        ('momentum_lookback', 'momentum_skip', 'trend_lookback', 'liquidity_lookback')})
    eligible = evaluate_eligibility(features, list_dates=manifest['universe'],
        trend_lookback=config['trend_lookback'],
        minimum_average_amount_cny=config['minimum_average_amount_cny'],
        split_start=start, split_end=end)
    # 未完结周的最后观测不生成可成交历史订单，避免每日延长样本改变历史。
    rebalances = [d for d in weekly_last_trading_dates(panel.date.unique()) if d < panel.date.max()]
    _, weights, targets = rank_and_build_targets(eligible, rebalances, top_n=config['top_n'])
    signals = _signals_from_targets(targets)
    account_config = _account_config(config)
    account = AccountBacktestEngine(account_config).run(panel, signals, events)
    zero = AccountBacktestEngine(_account_config(config, zero_cost=True)).run(panel, signals, events)
    primary_panel = panel.loc[panel.symbol == config['benchmarks']['primary']].copy()
    benchmark_signals = _primary_benchmark_signals(primary_panel, config['benchmarks']['primary'],
        account_config.liquidity_lookback, config['benchmarks']['primary_initial_target_weight'])
    benchmark = AccountBacktestEngine(account_config).run(primary_panel, benchmark_signals, events)
    reference = replay_reference_ledger(account_config.initial_cash, account.trades, account.event_log,
        panel, event_book=[e.to_dict() for e in events])
    reconciliation = reconcile_ledgers(account, reference)
    if reconciliation['status'] != 'PASSED':
        raise ValueError('daily tracking independent ledger mismatch')
    performance = audited_metrics(account.portfolio_history, account.trades,
        benchmark.portfolio_history, zero.portfolio_history, account_config.periods_per_year)
    with atomic_directory(target, target.parent / '.tmp') as temp:
        write_json(temp / 'performance.json', performance)
        write_json(temp / 'identity.json', identity)
        write_json(temp / 'reconciliation.json', reconciliation)
        write_json(temp / 'resolved_config.json', config)
        write_json(temp / 'event_book.json', {'events': event_rows})
        for name, frame in {'nav_daily': account.portfolio_history, 'fills': account.trades,
                'orders': account.orders, 'target_weights': weights, 'signals': _signals_frame(signals),
                'benchmark_nav': benchmark.portfolio_history}.items():
            frame.to_csv(temp / (name + '.csv'), index=False)
        (temp / 'report.md').write_text('# 固定参数每日回测\n\n'
            f'样本：{start} 至 {end}。数据 hash：{manifest["content_hash"]}。\n\n'
            '日常跟踪，不是未查看的 Holdout；不自动调参、不执行实盘。\n\n'
            + '\n'.join(f'- {k}: {v}' for k, v in performance.items()), encoding='utf-8')
        write_json(temp / 'manifest.json', {'experiment_hash': digest,
            'files': [{'path': p.name, 'sha256': sha256_file(p)} for p in sorted(temp.iterdir()) if p.is_file()]})
    return {'status': 'SUCCESS', 'output_dir': str(target), **identity}
