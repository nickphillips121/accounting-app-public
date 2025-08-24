from datetime import datetime
from ..extensions import db

class BaseModel(db.Model):
    __abstract__ = True
    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    updated_by_user_id = db.Column(db.Integer, nullable=True)

def register_models():
    # Import all models so SQLAlchemy sees them before create_all()
    from .user import User
    from .settings import Settings
    from .accounting import Account, Transaction, TransactionLine, FXRate
    from .schedules import Schedule, ScheduleLine
    from .fixed_assets import FixedAsset, DepreciationRun
    from .investments import InvestmentInstrument, InvestmentTrade, InvestmentValuation
    from .backups import BackupRun
