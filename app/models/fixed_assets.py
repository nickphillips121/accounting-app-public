from datetime import datetime, date
from calendar import monthrange
from dateutil.relativedelta import relativedelta
from ..extensions import db

def first_day(d: date) -> date:
    return date(d.year, d.month, 1)

def last_day(d: date) -> date:
    return date(d.year, d.month, monthrange(d.year, d.month)[1])

def add_months(d: date, n: int) -> date:
    return d + relativedelta(months=n)

def monthly_periods(start_date: date, months: int):
    """Yield (period_start, period_end) for each month."""
    cur = first_day(start_date)
    for _ in range(months):
        ps = cur
        pe = last_day(cur)
        yield ps, pe
        cur = add_months(cur, 1)

class FixedAsset(db.Model):
    __tablename__ = 'fixed_assets'
    id = db.Column(db.Integer, primary_key=True)
    asset_code = db.Column(db.String(50), nullable=False)
    name = db.Column(db.String(255), nullable=False)
    purchase_date = db.Column(db.Date, nullable=False)
    cost_base = db.Column(db.Float, nullable=False)
    useful_life_months = db.Column(db.Integer, nullable=False)
    salvage_value_base = db.Column(db.Float, default=0.0)
    asset_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    accum_dep_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    dep_expense_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    status = db.Column(db.String(20), nullable=False, default='ACTIVE', server_default='ACTIVE')

class DepreciationRun(db.Model):
    __tablename__ = 'depreciation_runs'
    id = db.Column(db.Integer, primary_key=True)
    asset_id = db.Column(db.Integer, db.ForeignKey('fixed_assets.id'), nullable=False)
    period_start = db.Column(db.Date, nullable=True)
    period_end = db.Column(db.Date, nullable=False)
    amount_base = db.Column(db.Float, nullable=False)
    posted_transaction_id = db.Column(db.Integer, db.ForeignKey('transactions.id'), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
