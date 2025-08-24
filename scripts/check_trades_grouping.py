#!/usr/bin/env python3
"""Show how InvestmentTrade rows are grouped by holding account.

Prints:
- total trades
- counts by holding account (code + name)
- trades with NULL holding_account_id (top 20), with instrument codes
"""
from app import create_app
from app.extensions import db
from app.models.investments import InvestmentTrade, InvestmentInstrument
from app.models.accounting import Account
from sqlalchemy import func

app = create_app()
with app.app_context():
    total = db.session.query(func.count(InvestmentTrade.id)).scalar()
    print(f"Total trades: {total}")

    rows = (db.session.query(Account.code, Account.name, func.count(InvestmentTrade.id))
            .join(InvestmentTrade, InvestmentTrade.holding_account_id == Account.id)
            .group_by(Account.code, Account.name)
            .order_by(Account.code)
            .all())
    print("\nTrades by holding account:")
    if not rows:
        print("  (none)")
    for code, name, cnt in rows:
        print(f"  {code:>10}  {name:<30}  {cnt}")

    nulls = (db.session.query(InvestmentTrade, InvestmentInstrument)
             .join(InvestmentInstrument, InvestmentInstrument.id == InvestmentTrade.instrument_id)
             .filter(InvestmentTrade.holding_account_id == None)
             .order_by(InvestmentTrade.trade_date.desc(), InvestmentTrade.id.desc())
             .limit(20)
             .all())
    nnull = (db.session.query(func.count(InvestmentTrade.id))
             .filter(InvestmentTrade.holding_account_id == None).scalar())
    print(f"\nTrades with NULL holding_account_id: {nnull}")
    for t, i in nulls:
        print(f"  {t.trade_date}  {i.instrument_code:>12}  action={t.action:<4}  units={t.units:<10}  total_base={t.total_base:<10}")
