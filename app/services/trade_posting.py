from decimal import Decimal, ROUND_HALF_UP
from datetime import date
from ..extensions import db
from ..models.accounting import Account, Transaction, TransactionLine
from ..models.investments import Investment, InvestmentTrade
from .positions import wac_position_asof

TWO = Decimal('0.01')

def _get_or_create_account(code: str, name: str, typ: str):
    acc = Account.query.filter_by(code=code).first()
    if acc:
        return acc
    acc = Account(code=code, name=name, type=typ, default_currency='GBP')
    db.session.add(acc)
    db.session.flush()
    return acc

def _pick_investment_asset_account(inv: Investment):
    if inv.account_id:
        acc = Account.query.get(inv.account_id)
        if acc:
            return acc
    # fallback: 1200 Investments or first ASSET
    acc = Account.query.filter_by(code='1200').first()
    if acc:
        return acc
    acc = Account.query.filter_by(type='ASSET').order_by(Account.code).first()
    if acc:
        return acc
    # last resort: create 1200
    return _get_or_create_account('1200', 'Investments', 'ASSET')

def _pick_bank_account():
    acc = Account.query.filter_by(code='1100').first()
    if acc:
        return acc
    acc = Account.query.filter_by(type='ASSET').order_by(Account.code).first()
    if acc:
        return acc
    return _get_or_create_account('1100', 'Bank', 'ASSET')

def _pick_gains_account():
    acc = Account.query.filter_by(code='4100').first()
    if acc:
        return acc
    # create default gains account as INCOME
    return _get_or_create_account('4100', 'Investment Gains', 'INCOME')

def post_trade_journal(trade_id: int):
    """Create a GL journal for the given trade id using WAC relief for sells.
    Returns created Transaction.id
    """
    tr: InvestmentTrade = InvestmentTrade.query.get(trade_id)
    assert tr, "Trade not found"
    inv: Investment = Investment.query.get(tr.investment_id)
    assert inv, "Investment not found"

    asset_acc = _pick_investment_asset_account(inv)
    bank_acc = _pick_bank_account()
    gains_acc = _pick_gains_account()

    tdate = tr.trade_date
    desc = f"INV {tr.type} {inv.name} {tr.units} @ {tr.price_per_unit_base}"
    ref = f"INV-{inv.id}-{tr.id}"

    lines = []

    if tr.type == 'BUY':
        amount = Decimal(str(tr.total_consideration_base)).quantize(TWO)
        # Dr Investment Asset, Cr Bank
        lines.append((asset_acc.id, amount))          # debit +
        lines.append((bank_acc.id, -amount))          # credit -
    else:  # SELL
        # determine relieved cost from WAC just BEFORE the trade (as_of = trade_date)
        pos_before = wac_position_asof(inv.id, tdate)
        units_on_hand = Decimal(str(pos_before['units']))
        if units_on_hand <= 0:
            relieved_cost = Decimal('0.00')
        else:
            avg_cost = Decimal(str(pos_before['avg_cost_per_unit']))
            relieved_cost = (Decimal(str(tr.units)) * avg_cost).quantize(TWO, rounding=ROUND_HALF_UP)

        proceeds_net = Decimal(str(tr.total_consideration_base)).quantize(TWO)

        gain = (proceeds_net - relieved_cost).quantize(TWO)

        # Dr Bank (proceeds)
        lines.append((bank_acc.id, proceeds_net))
        # Cr Investment Asset (relieved cost)
        lines.append((asset_acc.id, -relieved_cost))
        # Gain/Loss to P&L (INCOME): credit for gain, debit for loss
        if gain != Decimal('0.00'):
            gl_amt = -gain if gain > 0 else abs(gain)  # positive gain -> credit (negative number); loss -> debit (positive)
            lines.append((gains_acc.id, gl_amt))

    # Create Transaction + Lines
    txn = Transaction(date=tdate, description=desc, reference=ref)
    db.session.add(txn)
    db.session.flush()

    for account_id, amount_base in lines:
        db.session.add(TransactionLine(
            transaction_id=txn.id,
            account_id=account_id,
            amount_base=float(amount_base),
            currency_code='GBP',
            amount_foreign=None,
            fx_rate_to_base=1.0,
            memo=f'Auto-posted for {ref}'
        ))

    # Validate balance (sum should be zero)
    total = sum(Decimal(str(a)) for _, a in lines)
    assert total.quantize(TWO) == Decimal('0.00'), f"Auto journal not balanced: {total}"

    db.session.commit()
    return txn.id
