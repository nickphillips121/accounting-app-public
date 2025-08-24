from datetime import datetime
from ..extensions import db

class InvestmentInstrument(db.Model):
    __tablename__ = 'inv_instruments'
    id = db.Column(db.Integer, primary_key=True)
    instrument_code = db.Column(db.String(64), unique=True, nullable=False)  # your ID
    name = db.Column(db.String(255), nullable=False)
    base_currency = db.Column(db.String(3), default='GBP')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class InvestmentTrade(db.Model):
    __tablename__ = 'inv_trades'
    id = db.Column(db.Integer, primary_key=True)
    instrument_id = db.Column(db.Integer, db.ForeignKey('inv_instruments.id'), nullable=False)
    holding_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)  # NEW: which GL account holds this
    trade_date = db.Column(db.Date, nullable=False)
    action = db.Column(db.String(8), nullable=False)  # BUY or SELL
    units = db.Column(db.Float, nullable=False)
    price_foreign = db.Column(db.Float, nullable=True)
    fees_foreign = db.Column(db.Float, nullable=True)
    currency_code = db.Column(db.String(3), nullable=True)
    fx_rate_to_base = db.Column(db.Float, nullable=True)
    total_foreign = db.Column(db.Float, nullable=True)
    total_base = db.Column(db.Float, nullable=False)  # BUY positive (cash out), SELL positive (cash in)
    memo = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class InvestmentValuation(db.Model):
    __tablename__ = 'inv_valuations'
    id = db.Column(db.Integer, primary_key=True)
    instrument_id = db.Column(db.Integer, db.ForeignKey('inv_instruments.id'), nullable=False)
    valuation_date = db.Column(db.Date, nullable=False)
    mv_per_unit_base = db.Column(db.Float, nullable=False)  # entered manually in base (GBP)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
