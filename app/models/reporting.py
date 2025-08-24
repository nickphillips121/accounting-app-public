from datetime import datetime
from ..extensions import db

class ReportCategory(db.Model):
    __tablename__ = 'report_categories'
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(64), unique=True, nullable=False)
    name = db.Column(db.String(255), nullable=False)
    statement = db.Column(db.String(2), nullable=False)  # 'BS' or 'PL'
    section_order = db.Column(db.Integer, default=0)
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
