from ..extensions import db
from .base import BaseModel

class Schedule(BaseModel):
    __tablename__ = "schedules"
    name = db.Column(db.String(120), nullable=False)
    type = db.Column(db.String(16), nullable=False)  # PREPAYMENT or ACCRUAL
    origin_transaction_id = db.Column(db.Integer, db.ForeignKey("transactions.id"), nullable=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    total_amount_base = db.Column(db.Numeric(14,2), nullable=False)
    frequency = db.Column(db.String(16), default="MONTHLY", nullable=False)
    debit_account_id = db.Column(db.Integer, db.ForeignKey("accounts.id"), nullable=False)
    credit_account_id = db.Column(db.Integer, db.ForeignKey("accounts.id"), nullable=False)
    auto_post = db.Column(db.Boolean, default=False, nullable=False)

class ScheduleLine(BaseModel):
    __tablename__ = "schedule_lines"
    schedule_id = db.Column(db.Integer, db.ForeignKey("schedules.id"), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False)
    amount_base = db.Column(db.Numeric(14,2), nullable=False)
    posted_transaction_id = db.Column(db.Integer, db.ForeignKey("transactions.id"), nullable=True)

    __table_args__ = (db.UniqueConstraint("schedule_id","date", name="uq_schedule_line"),)
