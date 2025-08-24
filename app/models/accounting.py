from ..extensions import db
from .base import BaseModel

class Account(BaseModel):
    __tablename__ = "accounts"
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    type = db.Column(db.String(16), nullable=False)  # ASSET, LIABILITY, EQUITY, INCOME, EXPENSE
    parent_id = db.Column(db.Integer, db.ForeignKey("accounts.id"), nullable=True)
    default_currency = db.Column(db.String(3), default="GBP", nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    report_category_id = db.Column(db.Integer, db.ForeignKey('report_categories.id'), nullable=True)

class Transaction(BaseModel):
    __tablename__ = "transactions"
    date = db.Column(db.Date, nullable=False)
    description = db.Column(db.String(255), nullable=True)
    reference = db.Column(db.String(64), nullable=True)

class TransactionLine(BaseModel):
    __tablename__ = "transaction_lines"
    transaction_id = db.Column(db.Integer, db.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = db.Column(db.Integer, db.ForeignKey("accounts.id"), nullable=False, index=True)
    amount_base = db.Column(db.Numeric(14,2), nullable=False)  # signed
    currency_code = db.Column(db.String(3), default="GBP", nullable=False)
    amount_foreign = db.Column(db.Numeric(14,2), nullable=True)
    fx_rate_to_base = db.Column(db.Numeric(14,6), nullable=False, default=1.0)
    memo = db.Column(db.String(255), nullable=True)

class FXRate(BaseModel):
    __tablename__ = "fx_rates"
    date = db.Column(db.Date, nullable=False)
    currency_code = db.Column(db.String(3), nullable=False)
    rate_to_base = db.Column(db.Numeric(14,6), nullable=False)
    source = db.Column(db.String(64), nullable=True)

    __table_args__ = (db.UniqueConstraint("date","currency_code", name="uq_fx_date_ccy"),)
