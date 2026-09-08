"""Resolve new cash distributions from evidence, never infer shares from factors."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from quant_lab.backtest.corporate_actions import CorporateActionEvent, CorporateActionType, load_event_book
from quant_lab.data.daily_update import UpdateBlocked
from quant_lab.data.providers.tushare_etf import TushareETFProvider
from quant_lab.data.reliability import canonical_json, sha256_bytes, write_json
from quant_lab.data.symbols import SymbolMapper


def cash_event(row: dict, symbol: str, observed, previous_close: float,
               previous_factor: float, factor: float, evidence_hash: str):
    date = pd.Timestamp(observed)
    if (row.get('ts_code') != SymbolMapper.to_tushare(symbol)
            or row.get('div_proc') != '实施' or str(row.get('ex_date')) != date.strftime('%Y%m%d')):
        raise UpdateBlocked('DIVIDEND_IDENTITY_OR_STATUS_INVALID', {'symbol': symbol})
    try:
        record, ex, pay, ann = [pd.to_datetime(str(row[k]), format='%Y%m%d').date()
                               for k in ('record_date', 'ex_date', 'pay_date', 'ann_date')]
        amount = float(row['div_cash'])
    except (KeyError, ValueError, TypeError) as exc:
        raise UpdateBlocked('DIVIDEND_TERMS_INCOMPLETE', {'symbol': symbol}) from exc
    if ann > record or amount <= 0:
        raise UpdateBlocked('DIVIDEND_TIMING_INVALID', {'symbol': symbol})
    # Provider factors are recorded to four decimal places; prices to 0.001 CNY.
    # Require cash-only mechanics to fit the source rounding interval, not an arbitrary % threshold.
    eps = 0.00005
    if min(factor, previous_factor) <= eps:
        raise UpdateBlocked('FACTOR_PRECISION_INSUFFICIENT')
    low = (previous_close - .0005) * (1 - (previous_factor + eps) / (factor - eps))
    high = (previous_close + .0005) * (1 - (previous_factor - eps) / (factor + eps))
    if not low <= amount <= high:
        raise UpdateBlocked('FACTOR_CHANGE_NOT_EXPLAINED_BY_CASH', {'symbol': symbol,
            'date': date.date().isoformat(), 'cash': amount, 'implied_interval': [low, high]})
    return CorporateActionEvent(event_id=f'{symbol}-{date:%Y%m%d}-CASH', symbol=symbol,
        event_type=CorporateActionType.CASH_DISTRIBUTION, record_date=record, ex_date=ex,
        pay_date=pay, cash_per_share=amount, factor_observation_date=date.date(),
        source='https://tushare.pro/document/2?doc_id=120', source_hash=evidence_hash,
        verification_status='VERIFIED')


def tracking_events(root: Path, book: Path, panel: pd.DataFrame, provider=None):
    events = load_event_book(book)
    covered = {(e.symbol, pd.Timestamp(e.factor_observation_date)) for e in events
               if e.event_type not in {CorporateActionType.OTHER, CorporateActionType.UNRESOLVED}}
    ordered = panel.sort_values(['symbol', 'date']).copy()
    grouped = ordered.groupby('symbol')
    ordered['previous_factor'] = grouped.adj_factor.shift(1)
    ordered['previous_close'] = grouped.raw_close.shift(1)
    changes = ordered.loc[ordered.previous_factor.notna()
        & ((ordered.adj_factor - ordered.previous_factor).abs() > 1e-12)]
    store = root / 'data/daily/corporate_action_evidence'
    for value in changes.itertuples():
        if (value.symbol, value.date) in covered:
            continue
        key = f'{value.symbol}-{value.date:%Y%m%d}'
        index = store / (key + '.json')
        if index.exists():
            payload = json.loads(index.read_text(encoding='utf-8'))
            if sha256_bytes(canonical_json(payload['response'])) != payload['response_hash']:
                raise UpdateBlocked('DIVIDEND_EVIDENCE_CORRUPTED')
        else:
            p = provider or TushareETFProvider(minimum_interval_seconds=1)
            frame, _ = p._call('fund_div', {'ts_code': SymbolMapper.to_tushare(value.symbol),
                'ex_date': value.date.strftime('%Y%m%d')}, allow_empty=True)
            response = json.loads(frame.to_json(orient='records'))
            payload = {'interface': 'fund_div', 'response': response,
                'response_hash': sha256_bytes(canonical_json(response))}
            # Failed/empty responses are recorded but not cached as resolved evidence.
            write_json(store / 'raw' / (payload['response_hash'] + '.json'), payload)
        if len(payload['response']) != 1:
            raise UpdateBlocked('CORPORATE_ACTION_REQUIRES_MANUAL_EVIDENCE',
                {'symbol': value.symbol, 'date': str(value.date.date())})
        event = cash_event(payload['response'][0], value.symbol, value.date,
            value.previous_close, value.previous_factor, value.adj_factor, payload['response_hash'])
        write_json(index, payload)
        events.append(event)
    return events
