"""Generate current, read-only evidence and optionally replay bounded experiments."""
import argparse
import ast
import json
import platform
import socket
import subprocess
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

from quant_lab.audit.lookahead import scan_strategy_paths
from quant_lab.data.reliability import git_state, sha256_file, source_tree_hash, verify_manifest_files, write_json
from quant_lab.research.experiment import DATASET
from quant_lab.research.phase4a_experiment import run_phase4a_experiment


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--replay', action='store_true')
    args = parser.parse_args()
    root = Path.cwd()
    destination = root / 'outputs/project_audit' / uuid4().hex[:12]
    destination.mkdir(parents=True)
    inventory = []
    for path in sorted((root / 'src').rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        inventory.append({'path': path.relative_to(root).as_posix(), 'sha256': sha256_file(path),
            'lines': len(path.read_text(encoding='utf-8').splitlines()),
            'definitions': [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]})
    write_json(destination / 'module_inventory.json', inventory)
    snapshot = {'git': git_state(root), 'python': platform.python_version(), 'source_tree_hash': source_tree_hash(root),
        'modules': len(inventory), 'lookahead': scan_strategy_paths(root), 'network_attempts': 0}
    snapshot['dependencies'] = subprocess.run(['python', '-m', 'pip', 'check'], capture_output=True, text=True).stdout.strip()
    dataset = root / DATASET
    manifest = json.loads((dataset / 'manifest.json').read_text(encoding='utf-8'))
    verify_manifest_files(dataset, manifest)
    frozen_checksums = {r['path']: sha256_file(dataset / r['path']) for r in manifest['files']}
    panel = pd.read_csv(dataset / 'price_panel.csv', parse_dates=['date'], dtype={'symbol': str})
    numeric = panel[['raw_open', 'raw_high', 'raw_low', 'raw_close', 'adj_factor', 'volume', 'amount']]
    snapshot['dataset'] = {'id': manifest['dataset_id'], 'content_hash': manifest['content_hash'],
        'file_checksums': frozen_checksums, 'rows': len(panel), 'symbols': sorted(panel.symbol.unique()),
        'min_date': str(panel.date.min().date()), 'max_date': str(panel.date.max().date()),
        'duplicate_keys': int(panel.duplicated(['date', 'symbol']).sum()),
        'nonfinite_cells': int((~np.isfinite(numeric)).sum().sum()),
        'research_rows_pre_holdout': int((panel.date < '2024-01-01').sum())}
    events = json.loads((root / 'artifacts/audit/phase4a/corporate_actions/event_book.json').read_text(encoding='utf-8'))['events']
    snapshot['events'] = {'count': len(events), 'types': pd.Series([e['event_type'] for e in events]).value_counts().to_dict(),
        'source_date_differs_from_observation': [{k: e[k] for k in ('event_id', 'symbol', 'effective_date', 'factor_observation_date')}
            for e in events if e['event_type'] != 'CASH_DISTRIBUTION' and e['effective_date'] != e['factor_observation_date']],
        'official_source_reverified_this_run': False}
    if args.replay:
        attempts = []
        def block_network(*args, **kwargs):
            attempts.append('attempt')
            raise RuntimeError('network forbidden during audit replay')
        socket.socket.connect = block_network
        socket.create_connection = block_network
        snapshot['replays'] = {}
        for split in ('development', 'validation'):
            first = run_phase4a_experiment('configs/research/etf_momentum_trend_v1.1-audited.json', split,
                project_root=root, output_root=destination / 'replay_a')
            second = run_phase4a_experiment('configs/research/etf_momentum_trend_v1.1-audited.json', split,
                project_root=root, output_root=destination / 'replay_b')
            files_a = {p.relative_to(first.output_dir).as_posix(): sha256_file(p)
                       for p in first.output_dir.rglob('*') if p.is_file()}
            files_b = {p.relative_to(second.output_dir).as_posix(): sha256_file(p)
                       for p in second.output_dir.rglob('*') if p.is_file()}
            history = pd.read_parquet(first.output_dir / 'nav_daily.parquet')
            assert history.date.max() < pd.Timestamp('2024-01-01')
            snapshot['replays'][split] = {'experiment_id': first.experiment_id, 'path': str(first.output_dir),
                'repeat_id_equal': first.experiment_id == second.experiment_id, 'repeat_files_equal': files_a == files_b,
                'max_date': str(history.date.max().date()), 'rows': len(history), 'performance': first.performance,
                'reference_ledger': json.loads((first.output_dir / 'reference_ledger_reconciliation.json').read_text(encoding='utf-8'))}
            print(f'{split}: replay completed, repeat files equal={files_a == files_b}', flush=True)
        snapshot['network_attempts'] = len(attempts)
    snapshot['frozen_files_unchanged'] = all(sha256_file(dataset / p) == h for p, h in frozen_checksums.items())
    write_json(destination / 'verification.json', snapshot)
    print(f'audit_evidence={destination}', flush=True)


if __name__ == '__main__':
    main()
