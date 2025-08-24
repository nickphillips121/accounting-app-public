#!/usr/bin/env python3
"""Purge imported investment trades (and optionally orphan instruments).

Usage examples:
  # Delete ALL trades
  python one_off_purge_investments.py --all

  # Delete trades created in the last 30 minutes
  python one_off_purge_investments.py --minutes 30

  # Delete trades for specific instruments (comma-separated codes)
  python one_off_purge_investments.py --codes VOD.L,TSCO.L

  # Combine filters (intersection): codes + since minutes
  python one_off_purge_investments.py --codes VOD.L --minutes 15

Notes:
- After deleting trades, you can also remove instruments that no longer have any trades using --prune-instruments.
- Uses created_at timestamps (UTC naive) recorded at import/creation time.
"""

import argparse
from datetime import datetime, timedelta
from sqlalchemy import inspect
from app import create_app
from app.extensions import db
from app.models.investments import InvestmentTrade, InvestmentInstrument

def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--all', action='store_true', help='Delete ALL trades')
    g.add_argument('--minutes', type=int, help='Delete trades created in the last N minutes')
    ap.add_argument('--codes', type=lambda s: [x.strip() for x in s.split(',') if x.strip()], help='Instrument codes to restrict to (comma-separated)')
    ap.add_argument('--prune-instruments', action='store_true', help='After deleting trades, delete instruments with no remaining trades')
    args = ap.parse_args()

    app = create_app()
    with app.app_context():
        insp = inspect(db.engine)
        tables = set(insp.get_table_names())
        if 'inv_trades' not in tables:
            print('No inv_trades table found. Nothing to do.'); return

        q = InvestmentTrade.query

        if args.all:
            pass
        elif args.minutes is not None:
            cutoff = datetime.utcnow() - timedelta(minutes=args.minutes)
            q = q.filter(InvestmentTrade.created_at >= cutoff)

        if args.codes:
            # join to instruments to filter by instrument_code
            q = (q.join(InvestmentInstrument, InvestmentInstrument.id == InvestmentTrade.instrument_id)
                   .filter(InvestmentInstrument.instrument_code.in_(args.codes)))

        # Count and delete
        to_delete = q.count()
        print(f'Trades to delete: {to_delete}')
        if to_delete:
            q.delete(synchronize_session=False)
            db.session.commit()
            print('Deleted trades committed.')

        if args.prune_instruments:
            # Delete instruments that have no trades left
            remaining = db.session.query(InvestmentInstrument).all()
            removed = 0
            for inst in remaining:
                has_trades = db.session.query(InvestmentTrade.id).filter_by(instrument_id=inst.id).first() is not None
                if not has_trades:
                    db.session.delete(inst); removed += 1
            if removed:
                db.session.commit()
            print(f'Pruned instruments removed: {removed}')

if __name__ == '__main__':
    main()
