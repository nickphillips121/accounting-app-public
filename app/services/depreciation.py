from datetime import date
from calendar import monthrange
from decimal import Decimal
from flask import current_app
from ..extensions import db
from ..models.fixed_assets import FixedAsset, DepreciationRun, monthly_periods, first_day
from ..models.accounting import Transaction, TransactionLine

TWO = Decimal('0.01')

def _month_ends(start: date, months: int):
    y, m = start.year, start.month
    for _ in range(months):
        last = monthrange(y, m)[1]
        yield date(y, m, last)
        m = 1 if m == 12 else m + 1
        y = y + 1 if m == 1 else y

def _coerce_date(d):
    if d is None:
        return None
    if isinstance(d, date):
        return d
    # accept ISO strings from forms/CSV just in case
    try:
        return date.fromisoformat(str(d))
    except Exception:
        return None

def effective_dep_start(asset) -> date:
    """
    Pick the depreciation start:
    - prefer asset.dep_start_date
    - else fallback to asset.purchase_date
    Policy: by default use the exact day; if DEPR_FIRST_FULL_MONTH=True,
            use the first day of that month.
    """
    d = _coerce_date(getattr(asset, "dep_start_date", None)) or \
        _coerce_date(getattr(asset, "purchase_date", None))
    if d is None:
        raise ValueError("No valid depreciation start or purchase date on asset")
    if current_app.config.get("DEPR_FIRST_FULL_MONTH", False):
        return first_day(d)
    return d

def build_depreciation_schedule(asset, overwrite: bool = False):
    """
    Create monthly DepreciationRun rows for the asset if missing.
    Ensures BOTH period_start and period_end are set.
    """
    if overwrite:
        DepreciationRun.query.filter_by(asset_id=asset.id).delete()
        db.session.flush()

    # if schedule already exists, do nothing
    if DepreciationRun.query.filter_by(asset_id=asset.id).first():
        return

    start = effective_dep_start(asset)

    cost    = Decimal(asset.cost_base or 0)
    salvage = Decimal(asset.salvage_value_base or 0)
    life    = int(asset.useful_life_months or 0) or 1
    monthly = (cost - salvage) / life

    runs = []
    total = Decimal("0.00")
    for (ps, pe) in monthly_periods(start, life):
        amt = monthly.quantize(Decimal("0.01"))
        total += amt
        runs.append(DepreciationRun(
            asset_id=asset.id,
            period_start=ps,
            period_end=pe,
            amount_base=float(amt),
            posted_transaction_id=None
        ))

    # adjust rounding drift on the last month
    target = (cost - salvage).quantize(Decimal("0.01"))
    drift = (target - total).quantize(Decimal("0.01"))
    if runs:
        runs[-1].amount_base = float(Decimal(runs[-1].amount_base) + drift)

    db.session.add_all(runs)
    # do NOT commit here; caller decides

def post_run(run_id: int):
    run = DepreciationRun.query.get(run_id)
    assert run, "Depreciation run not found"
    if run.posted_transaction_id:
        return run.posted_transaction_id
    asset = FixedAsset.query.get(run.asset_id)
    assert asset, "Asset not found"
    amt = Decimal(str(run.amount_base)).quantize(TWO)
    desc = f"Depreciation — {asset.name}"
    ref = f"DEP-{asset.id}-{run.id}"
    txn = Transaction(date=run.period_end, description=desc, reference=ref)
    db.session.add(txn); db.session.flush()
    db.session.add(TransactionLine(transaction_id=txn.id, account_id=asset.dep_expense_account_id,
                                   amount_base=float(amt), currency_code='GBP', amount_foreign=None, fx_rate_to_base=1.0,
                                   memo='Depreciation expense'))
    db.session.add(TransactionLine(transaction_id=txn.id, account_id=asset.accum_dep_account_id,
                                   amount_base=float(-amt), currency_code='GBP', amount_foreign=None, fx_rate_to_base=1.0,
                                   memo='Accumulated depreciation'))
    db.session.flush()
    run.posted_transaction_id = txn.id
    db.session.commit()
    return txn.id

def unpost_run(run_id: int):
    run = DepreciationRun.query.get(run_id)
    assert run, "Depreciation run not found"
    if not run.posted_transaction_id:
        return False
    txn_id = run.posted_transaction_id
    txn = Transaction.query.get(txn_id)
    if txn:
        from ..models.accounting import TransactionLine as TL
        TL.query.filter_by(transaction_id=txn.id).delete()
        db.session.delete(txn)
    run.posted_transaction_id = None
    db.session.commit()
    return True

def post_due_to_date(asset_id: int, as_of: date):
    asset = FixedAsset.query.get(asset_id)
    assert asset, "Asset not found"
    build_depreciation_schedule(asset)
    runs = (DepreciationRun.query
            .filter(DepreciationRun.asset_id==asset.id, DepreciationRun.period_end<=as_of)
            .order_by(DepreciationRun.period_end).all())
    posted = []
    for r in runs:
        if r.posted_transaction_id is None:
            posted.append((r.id, post_run(r.id)))
    return posted
