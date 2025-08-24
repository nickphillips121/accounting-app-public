from ..extensions import db
from .base import BaseModel

class Settings(BaseModel):
    __tablename__ = "settings"
    base_currency = db.Column(db.String(3), default="GBP", nullable=False)
    year_end_month = db.Column(db.Integer, default=8, nullable=False)  # 8 = August
