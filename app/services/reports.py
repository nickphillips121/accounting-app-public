from datetime import date, datetime
from decimal import Decimal
from sqlalchemy import func, case
from ..extensions import db
from ..models.accounting import Account, Transaction, TransactionLine
from ..services.dateutils import prior_year_end_aug31

D = Decimal

def _as_date(s):
    if isinstance(s, date):
        return s
    return datetime.strptime(s, "%Y-%m-%d").date()

def trial_balance(as_of):
    as_of = _as_date(as_of)
    # Sum amounts per account up to as_of
    rows = (db.session.query(
                Account.code, Account.name, Account.type,
                func.coalesce(func.sum(TransactionLine.amount_base), 0).label('balance')
            )
            .join(TransactionLine, TransactionLine.account_id == Account.id)
            .join(Transaction, TransactionLine.transaction_id == Transaction.id)
            .filter(Transaction.date <= as_of)
            .group_by(Account.id)
            .order_by(Account.code)
            .all())
    data = [{"code": code, "name": name, "type": typ, "balance": float(b or 0)} for code, name, typ, b in rows]
    return data

def pl(date_from, date_to):
    df = _as_date(date_from); dt = _as_date(date_to)
    rows = (db.session.query(
                Account.code, Account.name, Account.type,
                func.coalesce(func.sum(TransactionLine.amount_base), 0).label('amount')
            )
            .join(TransactionLine, TransactionLine.account_id == Account.id)
            .join(Transaction, TransactionLine.transaction_id == Transaction.id)
            .filter(Transaction.date >= df, Transaction.date <= dt,
                    Account.type.in_(['INCOME','EXPENSE']))
            .group_by(Account.id)
            .order_by(Account.type, Account.code)
            .all())
    total_income = D('0')
    total_expense = D('0')
    lines = []
    for code, name, typ, amt in rows:
        amt = D(str(amt or 0))
        lines.append({"code": code, "name": name, "type": typ, "amount": float(amt)})
        if typ == 'INCOME':
            total_income += amt
        else:
            total_expense += amt
    net = total_income + total_expense  # note: expenses typically entered as negative
    return {
        "from": df.isoformat(),
        "to": dt.isoformat(),
        "lines": lines,
        "totals": {"income": float(total_income), "expenses": float(total_expense), "net": float(net)}
    }

def balance_sheet(as_of, comparative=None):
    as_of = _as_date(as_of)
    if comparative is None:
        comparative = prior_year_end_aug31(as_of)
    else:
        comparative = _as_date(comparative)

    def balances_at(dt):
        rows = (db.session.query(
                    Account.code, Account.name, Account.type,
                    func.coalesce(func.sum(TransactionLine.amount_base), 0).label('balance')
                )
                .join(TransactionLine, TransactionLine.account_id == Account.id)
                .join(Transaction, TransactionLine.transaction_id == Transaction.id)
                .filter(Transaction.date <= dt)
                .group_by(Account.id)
                .all())
        return { (code, name, typ): float(b or 0) for code, name, typ, b in rows }

    cur = balances_at(as_of)
    comp = balances_at(comparative)

    sections = {"ASSETS": [], "LIABILITIES": [], "EQUITY": []}
    totals = {"assets": 0.0, "liabilities": 0.0, "equity": 0.0}

    for (code, name, typ), bal in cur.items():
        cur_bal = bal
        comp_bal = comp.get((code, name, typ), 0.0)
        if typ in sections:
            sections[typ].append({"code": code, "name": name, "current": cur_bal, "comparative": comp_bal})
            key = typ.lower()
            totals[key] += cur_bal

    return {
        "as_of": as_of.isoformat(),
        "comparative": comparative.isoformat(),
        "sections": sections,
        "totals": totals
    }
