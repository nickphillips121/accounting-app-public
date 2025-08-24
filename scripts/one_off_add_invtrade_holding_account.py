#!/usr/bin/env python3
"""Add holding_account_id to inv_trades if missing (SQLite)."""
from sqlalchemy import text
from app import create_app
from app.extensions import db

app = create_app()

with app.app_context():
    with db.engine.connect() as conn:
        cols = [r[1] for r in conn.execute(text("PRAGMA table_info(inv_trades)")).fetchall()]
        if 'holding_account_id' not in cols:
            conn.execute(text("ALTER TABLE inv_trades ADD COLUMN holding_account_id INTEGER NULL REFERENCES accounts(id)"))
            print("Added inv_trades.holding_account_id")
        else:
            print("Column already exists")
print("Done.")
