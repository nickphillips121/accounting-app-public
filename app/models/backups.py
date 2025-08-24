from ..extensions import db
from .base import BaseModel

class BackupRun(BaseModel):
    __tablename__ = "backup_runs"
    file_path = db.Column(db.String(255), nullable=False)
    notes = db.Column(db.String(255), nullable=True)
