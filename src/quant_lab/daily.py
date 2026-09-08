"""Daily data publication and explicitly authorized fixed-strategy tracking."""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pandas as pd

from quant_lab.data.daily_update import IncrementalETFUpdate, UpdateBlocked
from quant_lab.data.providers.tushare_etf import TushareETFProvider
from quant_lab.data.reliability import sha256_file, source_tree_hash, write_json


def run_daily(config: dict, *, project_root: Path, as_of: datetime, dry_run=True,
              calendar=None, provider=None) -> tuple[dict, int]:
    root = Path(project_root).resolve()
    store = (root / config['store_root']).resolve()
    allowed = (root / 'data' / 'daily').resolve()
    if not store.is_relative_to(allowed) or store == allowed:
        raise ValueError('daily store must be a named child of data/daily; frozen paths forbidden')
    run_id = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid4().hex[:10]
    run_dir = root / 'outputs' / 'daily' / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    manifest = {'run_id': run_id, 'start_time': datetime.now(timezone.utc).isoformat(),
        'as_of': as_of.isoformat(), 'status': 'RUNNING', 'dry_run': dry_run,
        'expected_trade_date': None, 'latest_local_date_before': None, 'latest_local_date_after': None,
        'symbols_updated': [], 'rows_downloaded': 0, 'validation_status': 'NOT_RUN',
        'dataset_hash': None, 'strategy_status': 'NOT_RUN_HOLDOUT_LOCKED',
        'report_path': str(run_dir / 'report.md'), 'error': None,
        'source_tree_hash': source_tree_hash(root), 'holdout_start': '2024-01-01'}
    write_json(run_dir / 'run_manifest.json', manifest)
    exit_code = 0
    try:
        result = IncrementalETFUpdate(store, provider=provider or TushareETFProvider(
            minimum_interval_seconds=config.get('minimum_interval_seconds', 1.),
            max_attempts=config.get('max_attempts', 3), timeout_seconds=config.get('timeout_seconds', 30)),
            overlap_sessions=config.get('overlap_sessions', 5),
            seed_dataset=root / config['seed_dataset'] if config.get('seed_dataset') else None).run(
                config['symbols'], config['start_date'], as_of,
                publication_hour=config.get('publication_hour_shanghai', 20), dry_run=dry_run, calendar=calendar)
        manifest.update(result)
        manifest['data_status'] = result['status']
        if not dry_run and config.get('tracking'):
            from quant_lab.research.daily_tracking import run_tracking
            manifest['strategy_status'] = 'RUNNING'
            tracking = run_tracking(root, Path(result['dataset_path']), config['tracking'])
            manifest.update(status='SUCCESS', strategy_status=tracking['status'], tracking=tracking,
                holdout_status='OBSERVED_DAILY_TRACKING_NOT_UNSEEN')
            write_json(root / 'outputs/daily_tracking/latest.json', tracking)
        elif not dry_run:
            manifest['status'] = 'WARNING'
            manifest['warning'] = 'DATA_ONLY: current data is not an authorized research sample'
    except Exception as exc:
        exit_code = 1
        manifest.update(status='FAILED', validation_status=manifest.get('validation_status')
            if manifest.get('data_status') in {'SUCCESS', 'SKIPPED'} else 'FAILED',
            error={'type': type(exc).__name__, 'code': exc.code if isinstance(exc, UpdateBlocked) else 'UPDATE_EXCEPTION',
                   'details': exc.details if isinstance(exc, UpdateBlocked) else {}})
        if manifest['strategy_status'] == 'RUNNING':
            manifest['strategy_status'] = 'FAILED'
    manifest['end_time'] = datetime.now(timezone.utc).isoformat()
    manifest['exit_code'] = exit_code
    (run_dir / 'report.md').write_text(
        '# 每日运行\n\n' + '\n'.join(f'- {key}: {manifest.get(key)}' for key in
        ('run_id', 'status', 'expected_trade_date', 'latest_local_date_after', 'dataset_hash', 'strategy_status', 'error'))
        + '\n\n跟踪结果：' + str(manifest.get('tracking', {}).get('output_dir', '未生成'))
        + '\n固定参数跟踪不代表样本外有效性，不执行实盘。冻结研究不覆盖。\n', encoding='utf-8')
    write_json(run_dir / 'run_manifest.json', manifest)
    write_json(root / 'outputs' / 'daily' / 'last_run.json', {'run_id': run_id, 'status': manifest['status']})
    if manifest.get('data_status') in {'SUCCESS', 'SKIPPED'} and not dry_run:
        write_json(root / 'outputs' / 'daily' / 'last_data_success.json',
                   {'run_id': run_id, 'expected_trade_date': manifest['expected_trade_date'],
                    'dataset_hash': manifest['dataset_hash']})
    return manifest, exit_code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', default='configs/daily/etf_data.json')
    parser.add_argument('--as-of', help='Timezone-aware ISO time; defaults to now')
    parser.add_argument('--execute', action='store_true', help='Perform incremental data update; default is dry-run')
    parser.add_argument('--calendar-file', help='Offline provider-native calendar CSV for dry-run only')
    args = parser.parse_args()
    if args.execute and args.calendar_file:
        parser.error('execute requires a freshly requested provider calendar')
    root = Path.cwd()
    config = json.loads((root / args.config).read_text(encoding='utf-8'))
    as_of = datetime.fromisoformat(args.as_of) if args.as_of else datetime.now(timezone.utc)
    calendar = pd.read_csv(args.calendar_file, dtype={'cal_date': str}) if args.calendar_file else None
    manifest, exit_code = run_daily(config, project_root=root, as_of=as_of,
                                   dry_run=not args.execute, calendar=calendar)
    print(json.dumps({k: manifest[k] for k in ('run_id', 'status', 'report_path', 'exit_code')}, ensure_ascii=True))
    raise SystemExit(exit_code)


if __name__ == '__main__':
    main()
