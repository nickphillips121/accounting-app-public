#!/usr/bin/env python3
"""Create report_categories table and add accounts.report_category_id (if missing)."""
from sqlalchemy import text
from app import create_app
from app.extensions import db

app = create_app()

with app.app_context():
    conn = db.engine.connect()
    # Create table if missing
    conn.execute(text("""CREATE TABLE IF NOT EXISTS report_categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    statement TEXT NOT NULL, -- 'BS' or 'PL'
    section_order INTEGER DEFAULT 0,
    is_active BOOLEAN DEFAULT 1,
    created_at TEXT,
    updated_at TEXT
)"""))
    # Add FK column to accounts if missing
    cols = [r[1] for r in conn.execute(text("PRAGMA table_info(accounts)")).fetchall()]
    if 'report_category_id' not in cols:
        conn.execute(text("ALTER TABLE accounts ADD COLUMN report_category_id INTEGER NULL REFERENCES report_categories(id)"))
        print("Added accounts.report_category_id")
    else:
        print("accounts.report_category_id already exists")
    print("Done.")
