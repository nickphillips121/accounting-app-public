#!/usr/bin/env python3
"""One-off migration: add accounts.is_active if missing.

Usage:
    python one_off_migrate_is_active.py
"""
from sqlalchemy import text
from app import create_app
from app.extensions import db

app = create_app()

with app.app_context():
    with db.engine.connect() as conn:
        rows = conn.execute(text("PRAGMA table_info(accounts)")).fetchall()
        cols = [r[1] for r in rows]
        if "is_active" not in cols:
            conn.execute(text("ALTER TABLE accounts ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1"))
            print("Added accounts.is_active")
        else:
            print("accounts.is_active already present")
print("Done.")
