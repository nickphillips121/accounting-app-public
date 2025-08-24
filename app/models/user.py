from ..extensions import db
from flask_login import UserMixin
from .base import BaseModel

class User(UserMixin, BaseModel):
    __tablename__ = "users"
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    last_login_at = db.Column(db.DateTime, nullable=True)

    def get_id(self):
        return str(self.id)
