"""Isolated incremental ETF data store; never writes frozen research datasets."""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from datetime import datetime, time, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from quant_lab.data.providers import MarketDataRequest
from quant_lab.data.providers.tushare_etf import TushareETFProvider
from quant_lab.data.reliability import atomic_directory, canonical_json, sha256_bytes, sha256_file, verify_manifest_files, write_json
from quant_lab.data.source_store import SourceSnapshotStore
from quant_lab.data.symbols import SymbolMapper
from quant_lab.data.tushare_normalization import TushareETFNormalizer


class UpdateBlocked(ValueError):
    def __init__(self, code: str, details=None):
        self.code, self.details = code, details or {}
        super().__init__(code)


def expected_trade_date(calendar: pd.DataFrame, as_of: datetime, start: str,
                        publication_hour: int = 20) -> pd.Timestamp:
    """A publication cutoff is a local policy, not a provider freshness guarantee."""
    if as_of.tzinfo is None or not 0 <= publication_hour <= 23:
        raise UpdateBlocked("INVALID_AS_OF_OR_PUBLICATION_HOUR")
    local = as_of.astimezone(timezone(timedelta(hours=8)))
    today = pd.Timestamp(local.date())
    dates = pd.to_datetime(calendar['cal_date'].astype(str), format='%Y%m%d', errors='raise')
    flags = pd.to_numeric(calendar['is_open'], errors='raise')
    required = set(pd.date_range(start, today, freq='D'))
    if (dates.duplicated().any() or dates.isna().any()
            or not required.issubset(set(dates)) or not flags.isin([0, 1]).all()
            or not calendar['exchange'].eq('SSE').all()):
        raise UpdateBlocked("CALENDAR_INCOMPLETE_OR_INVALID")
    cutoff = today if local.time() >= time(publication_hour) else today - pd.Timedelta(days=1)
    candidates = dates[(flags == 1) & (dates <= cutoff) & (dates >= pd.Timestamp(start))]
    if candidates.empty:
        raise UpdateBlocked("NO_PUBLISHED_SESSION_IN_RANGE")
    return pd.Timestamp(candidates.max())


@contextmanager
def update_lock(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    path = root / 'update.lock'
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise UpdateBlocked('CONCURRENT_RUN_OR_STALE_LOCK') from exc
    try:
        os.write(fd, str(os.getpid()).encode('ascii'))
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


class IncrementalETFUpdate:
    def __init__(self, root: Path, *, provider=None, overlap_sessions: int = 5, seed_dataset=None):
        self.root = Path(root).resolve()
        if overlap_sessions < 1:
            raise ValueError('overlap_sessions must be positive')
        self.overlap = overlap_sessions
        self.provider = provider or TushareETFProvider()
        self.store = SourceSnapshotStore(self.root / 'raw', self.root / '.tmp')
        self.seed_dataset = Path(seed_dataset).resolve() if seed_dataset else None

    def _seed(self):
        if self.seed_dataset is None:
            return None, None
        manifest = json.loads((self.seed_dataset / 'manifest.json').read_text(encoding='utf-8'))
        verify_manifest_files(self.seed_dataset, manifest)
        panel = pd.read_csv(self.seed_dataset / 'price_panel.csv', parse_dates=['date'], dtype={'symbol': str})
        return panel, {'path': str(self.seed_dataset), 'manifest_sha256': sha256_file(self.seed_dataset / 'manifest.json')}

    def current(self):
        pointer = self.root / 'latest.json'
        if not pointer.exists():
            return None, None
        identity = json.loads(pointer.read_text(encoding='utf-8'))
        target = self.root / 'processed' / identity['dataset_id']
        manifest = json.loads((target / 'manifest.json').read_text(encoding='utf-8'))
        verify_manifest_files(target, manifest)
        if identity['dataset_id'] != manifest['dataset_id']:
            raise UpdateBlocked('POINTER_IDENTITY_MISMATCH')
        panel = pd.read_csv(target / 'price_panel.csv', parse_dates=['date'], dtype={'symbol': str})
        return panel, manifest

    def rebuild_from_raw(self, dataset_id: str) -> tuple[pd.DataFrame, str]:
        """Replay immutable native snapshots and lineage without reading processed bars."""
        if len(dataset_id) != 16 or any(c not in '0123456789abcdef' for c in dataset_id):
            raise UpdateBlocked('INVALID_DATASET_ID')
        chain, seen = [], set()
        current_id = dataset_id
        while current_id:
            if current_id in seen or len(current_id) != 16 or any(c not in '0123456789abcdef' for c in current_id):
                raise UpdateBlocked('INVALID_LINEAGE_CHAIN')
            seen.add(current_id)
            directory = self.root / 'processed' / current_id
            manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
            expected = next(r['sha256'] for r in manifest['files'] if r['path'] == 'lineage.json')
            if sha256_file(directory / 'lineage.json') != expected:
                raise UpdateBlocked('CORRUPTED_LINEAGE')
            lineage = json.loads((directory / 'lineage.json').read_text(encoding='utf-8'))
            chain.append((manifest, lineage))
            current_id = lineage['parent_dataset_id']
        columns = ['date', 'symbol', 'raw_open', 'raw_high', 'raw_low', 'raw_close', 'adj_factor', 'volume', 'amount']
        all_frames = []
        for manifest, lineage in reversed(chain):
            seed = lineage.get('seed_dataset')
            if seed:
                directory = Path(seed['path'])
                if sha256_file(directory / 'manifest.json') != seed['manifest_sha256']:
                    raise UpdateBlocked('SEED_IDENTITY_CHANGED')
                seed_manifest = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
                verify_manifest_files(directory, seed_manifest)
                all_frames.append(pd.read_csv(directory / 'price_panel.csv', parse_dates=['date'],
                    dtype={'symbol': str})[columns])
            sources = {}
            for relative in lineage['incoming_snapshots']:
                directory = (self.root / relative).resolve()
                if not directory.is_relative_to(self.root / 'raw'):
                    raise UpdateBlocked('RAW_PATH_OUTSIDE_STORE')
                snapshot = self.store.load(directory)
                if snapshot.interface != 'trade_cal':
                    sources[(snapshot.symbol, snapshot.interface)] = snapshot
            for symbol in sorted({key[0] for key in sources}):
                daily, adj = sources[(symbol, 'fund_daily')], sources[(symbol, 'fund_adj')]
                p = TushareETFNormalizer().normalize_symbol(daily, adj, 'daily-v1').panel[columns]
                all_frames.append(p)
        combined = pd.concat(all_frames, ignore_index=True)
        # Overlap is only collapsed after proving all numeric observations agree.
        grouped = combined.groupby(['date', 'symbol'])[columns[2:]]
        if not np.isclose(grouped.min().to_numpy(), grouped.max().to_numpy(),
                          rtol=1e-10, atol=1e-12).all():
            raise UpdateBlocked('RAW_REBUILD_CONFLICT')
        panel = combined.drop_duplicates(['date', 'symbol'], keep='last').sort_values(['date', 'symbol']).reset_index(drop=True)
        _validate_bars(panel)
        anchor = panel.groupby('symbol').adj_factor.transform('first')
        for part in ('open', 'high', 'low', 'close'):
            panel['adj_' + part] = panel['raw_' + part] * panel.adj_factor / anchor
        content_hash = sha256_bytes(panel.to_csv(index=False, lineterminator='\n', float_format='%.12g').encode('utf-8'))
        if content_hash != chain[0][0]['content_hash']:
            raise UpdateBlocked('RAW_REBUILD_HASH_MISMATCH')
        return panel, content_hash

    def run(self, symbols: dict[str, str], start: str, as_of: datetime, *,
            publication_hour: int = 20, dry_run: bool = False, calendar=None) -> dict:
        with update_lock(self.root):
            return self._run(symbols, start, as_of, publication_hour, dry_run, calendar)

    def _run(self, symbols, start, as_of, publication_hour, dry_run, calendar):
        if not symbols or len(symbols) != len(set(symbols)):
            raise UpdateBlocked('INVALID_UNIVERSE')
        for symbol, listed in symbols.items():
            SymbolMapper.to_tushare(symbol)
            if pd.isna(pd.Timestamp(listed)):
                raise UpdateBlocked('VERIFIED_LIST_DATE_REQUIRED')
        current, previous = self.current()
        seed_panel, seed_identity = self._seed()
        if current is None and seed_panel is not None:
            if set(seed_panel.symbol) != set(symbols):
                raise UpdateBlocked('SEED_UNIVERSE_MISMATCH')
            current = seed_panel.copy()
        latest = None if current is None else current.date.max()
        local_today = as_of.astimezone(timezone(timedelta(hours=8))).date().isoformat()
        request = MarketDataRequest(tuple(symbols), start, local_today)
        source_ids = []
        if calendar is None:
            response = self.provider.fetch_calendar(request)
            snapshot = self.store.write(response, request, 'tushare', self.provider.version)
            calendar = snapshot.frame
            source_ids.append(str(snapshot.directory.relative_to(self.root)))
        expected = expected_trade_date(calendar, as_of, start, publication_hour)
        sessions = pd.to_datetime(calendar.loc[pd.to_numeric(calendar.is_open) == 1, 'cal_date'].astype(str))
        sessions = pd.DatetimeIndex(sorted(set(sessions[(sessions >= pd.Timestamp(start)) & (sessions <= expected)])))
        if latest is not None and latest > expected:
            raise UpdateBlocked('AS_OF_PRECEDES_LOCAL_DATA')
        if previous and previous['universe'] != symbols:
            raise UpdateBlocked('UNIVERSE_CHANGE_REQUIRES_NEW_STORE')
        if previous and previous['start_date'] != start:
            raise UpdateBlocked('START_CHANGE_REQUIRES_NEW_STORE')
        prior_sessions = sessions[sessions <= latest] if latest is not None else sessions[:0]
        request_start = prior_sessions[max(0, len(prior_sessions) - self.overlap)] if len(prior_sessions) else sessions[0]
        plan = {'expected_trade_date': expected.date().isoformat(),
                'latest_local_date_before': latest.date().isoformat() if latest is not None else None,
                'latest_local_date_after': latest.date().isoformat() if latest is not None else None,
                'request_start': request_start.date().isoformat(), 'symbols_updated': [],
                'rows_downloaded': 0, 'validation_status': 'NOT_RUN',
                'dataset_hash': previous['content_hash'] if previous else None,
                'status': 'SKIPPED', 'reason': 'DRY_RUN' if dry_run else None}
        if dry_run:
            return plan
        new_panels = []
        revision_rows = []
        for symbol, listed in sorted(symbols.items()):
            first = max(request_start, pd.Timestamp(listed))
            if first > expected:
                raise UpdateBlocked('UNIVERSE_MEMBER_NOT_YET_LISTED', {'symbol': symbol})
            window = MarketDataRequest((symbol,), first.date().isoformat(), expected.date().isoformat())
            sources = []
            for interface in ('fund_daily', 'fund_adj'):
                response = self.provider.fetch_source_chunked(window, symbol, interface)
                snapshot = self.store.write(response, window, 'tushare', self.provider.version)
                source_ids.append(str(snapshot.directory.relative_to(self.root)))
                sources.append(snapshot)
                plan['rows_downloaded'] += len(snapshot.frame)
            normalized = TushareETFNormalizer().normalize_symbol(*sources, 'daily-v1').panel
            required = set(sessions[sessions >= first])
            if seed_panel is not None:
                seed_end = seed_panel.date.max()
                required = {d for d in required if d > seed_end} | set(seed_panel.loc[
                    (seed_panel.symbol == symbol) & (seed_panel.date >= first), 'date'])
            if set(normalized.date) != required:
                raise UpdateBlocked('PARTIAL_OR_UNEXPECTED_DATES', {'symbol': symbol,
                    'missing': sorted(d.date().isoformat() for d in required - set(normalized.date))})
            columns = ['date', 'symbol', 'raw_open', 'raw_high', 'raw_low', 'raw_close',
                       'adj_factor', 'volume', 'amount']
            incoming = normalized[columns].copy()
            _validate_bars(incoming)
            if current is not None:
                old = current.loc[(current.symbol == symbol) & (current.date >= first), columns]
                merged = old.merge(incoming, on=['date', 'symbol'], how='outer', suffixes=('_old', '_new'), indicator=True)
                if merged['_merge'].eq('left_only').any():
                    raise UpdateBlocked('HISTORY_SHRANK', {'symbol': symbol})
                overlap = merged.loc[merged['_merge'] == 'both']
                for col in columns[2:]:
                    changed = ~np.isclose(overlap[col + '_old'], overlap[col + '_new'], rtol=1e-10, atol=1e-12)
                    for row in overlap.loc[changed].itertuples(index=False):
                        revision_rows.append({'symbol': symbol, 'date': row.date.date().isoformat(), 'field': col})
            new_panels.append(incoming)
        if revision_rows:
            raise UpdateBlocked('PROVIDER_HISTORY_REVISED', {'revisions': revision_rows, 'snapshots': source_ids})
        frames = new_panels
        if current is not None:
            frames = [current.loc[current.date < request_start, new_panels[0].columns]] + frames
        panel = pd.concat(frames, ignore_index=True).sort_values(['date', 'symbol']).reset_index(drop=True)
        _validate_bars(panel)
        coverage = {}
        for symbol, listed in symbols.items():
            actual = set(panel.loc[panel.symbol == symbol, 'date'])
            required = set(sessions[sessions >= max(pd.Timestamp(start), pd.Timestamp(listed))])
            if seed_panel is not None:
                required = {d for d in required if d > seed_panel.date.max()} | set(
                    seed_panel.loc[seed_panel.symbol == symbol, 'date'])
            if actual != required:
                raise UpdateBlocked('FULL_COVERAGE_FAILED', {'symbol': symbol})
            coverage[symbol] = len(actual)
        # Fixed first-observation scale avoids revising every historic price on append.
        anchor = panel.groupby('symbol')['adj_factor'].transform('first')
        for part in ('open', 'high', 'low', 'close'):
            panel['adj_' + part] = panel['raw_' + part] * panel.adj_factor / anchor
        data = panel.to_csv(index=False, lineterminator='\n', float_format='%.12g').encode('utf-8')
        content_hash = sha256_bytes(data)
        identity = content_hash[:16]
        target = self.root / 'processed' / identity
        quality = {'status': 'PASS', 'rows': len(panel), 'coverage': coverage,
                   'duplicate_keys': 0, 'missing_dates': 0, 'revision_check_sessions': self.overlap}
        with atomic_directory(target, self.root / '.tmp') as temp:
            (temp / 'price_panel.csv').write_bytes(data)
            write_json(temp / 'quality_report.json', quality)
            write_json(temp / 'lineage.json', {'parent_dataset_id': previous['dataset_id'] if previous else None,
                'seed_dataset': seed_identity if previous is None else None,
                'incoming_snapshots': source_ids, 'adjustment': 'raw * factor / first_symbol_factor',
                'historical_revision_policy': 'BLOCK', 'research_holdout_unlocked': False})
            write_json(temp / 'manifest.json', {'dataset_id': identity, 'content_hash': content_hash,
                'universe': symbols, 'start_date': start, 'end_date': expected.date().isoformat(),
                'files': [{'path': p.name, 'sha256': sha256_file(p)} for p in sorted(temp.iterdir()) if p.is_file()]})
        verify_manifest_files(target, json.loads((target / 'manifest.json').read_text(encoding='utf-8')))
        write_json(self.root / 'latest.json', {'dataset_id': identity})
        plan.update(status='SKIPPED' if previous and identity == previous['dataset_id'] else 'SUCCESS',
                    reason='UNCHANGED' if previous and identity == previous['dataset_id'] else 'PUBLISHED',
                    latest_local_date_after=expected.date().isoformat(), dataset_hash=content_hash,
                    symbols_updated=sorted(symbols), validation_status='PASS', dataset_path=str(target))
        return plan


def _validate_bars(panel):
    numeric = panel[['raw_open', 'raw_high', 'raw_low', 'raw_close', 'adj_factor', 'volume', 'amount']]
    if panel.duplicated(['date', 'symbol']).any() or not np.isfinite(numeric.to_numpy()).all():
        raise UpdateBlocked('DUPLICATE_OR_NONFINITE_BARS')
    if (numeric.iloc[:, :5] <= 0).any().any() or (numeric[['volume', 'amount']] < 0).any().any():
        raise UpdateBlocked('INVALID_PRICE_OR_VOLUME')
    if ((panel.raw_high < panel[['raw_open', 'raw_close']].max(axis=1))
            | (panel.raw_low > panel[['raw_open', 'raw_close']].min(axis=1))).any():
        raise UpdateBlocked('INVALID_OHLC')
