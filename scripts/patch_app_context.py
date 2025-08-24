#!/usr/bin/env python3
import sys, re, os, shutil
from pathlib import Path

def patch_init_py(init_path: Path):
    src = init_path.read_text()

    # Ensure import
    if "from sqlalchemy import text" not in src:
        src = src.replace("from .extensions import db, login_manager",
                          "from .extensions import db, login_manager\nfrom sqlalchemy import text")

    # Insert or replace bootstrap_migrations()
    boot_fn = """
def bootstrap_migrations(app):
    \"\\"One-time pragmatic migrations for SQLite (adds columns if missing).\"\\"
    with app.app_context():
        with db.engine.connect() as conn:
            def has_column(table, col):
                rows = conn.execute(text(f\"PRAGMA table_info({table})\")).fetchall()
                cols = [r[1] for r in rows]
                return col in cols
            if not has_column('accounts','is_active'):
                conn.execute(text(\"ALTER TABLE accounts ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1\"))
"""
    if "def bootstrap_migrations(app):" in src:
        src = re.sub(r"def bootstrap_migrations\(app\):.*?(?=^\S|\Z)", boot_fn, src, flags=re.DOTALL|re.MULTILINE)
    else:
        src += "\n" + boot_fn + "\n"

    # Ensure it is called after db.create_all()
    if "bootstrap_migrations(app)" not in src:
        src = src.replace("db.create_all()", "db.create_all()\n        bootstrap_migrations(app)")

    init_path.write_text(src)

def patch_manage_py(manage_path: Path):
    m = manage_path.read_text()

    migrate_block = """
@cli.command(\"migrate\")
def migrate():
    \"\\"Apply pragmatic DB migrations (e.g., add accounts.is_active).\"\\"
    from sqlalchemy import text
    with app.app_context():
        engine = db.engine
        with engine.connect() as conn:
            def has_column(table, col):
                rows = conn.execute(text(f\"PRAGMA table_info({table})\")).fetchall()
                cols = [r[1] for r in rows]
                return col in cols
            changed = False
            if not has_column('accounts','is_active'):
                conn.execute(text(\"ALTER TABLE accounts ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1\"))
                click.echo(\"Added accounts.is_active\")
                changed = True
            if not changed:
                click.echo(\"No migrations needed.\")
"""

    if '@cli.command("migrate")' in m:
        # Replace existing migrate command block
        m = re.sub(r"@cli\.command\(\"migrate\"\)[\s\S]*?^(\s*)if __name__ == .*$",
                   migrate_block + "\n\\1if __name__ == \"__main__\":\n    cli()\n",
                   m, flags=re.DOTALL|re.MULTILINE)
    else:
        # Insert before the final if __name__ == "__main__"
        m = m.replace('if __name__ == "__main__":\n    cli()',
                      migrate_block + '\nif __name__ == "__main__":\n    cli()')

    manage_path.write_text(m)

def ensure_requirements(project: Path):
    req_path = project/"requirements.txt"
    if not req_path.exists():
        return
    req = req_path.read_text()
    def add(line, s):
        return s if line in s else (s + ("" if s.endswith("\n") else "\n") + line + "\n")
    req = add("Flask-SQLAlchemy>=3.1", req)
    req = add("python-dotenv>=1.0", req)
    req = add("click>=8.1", req)
    req_path.write_text(req)

def main():
    if len(sys.argv) != 2:
        print("Usage: python patch_app_context.py /absolute/path/to/your/project")
        sys.exit(1)
    project = Path(sys.argv[1]).resolve()
    init_py = project/"app"/"__init__.py"
    manage_py = project/"manage.py"
    if not init_py.exists() or not manage_py.exists():
        print("Could not find app/__init__.py or manage.py in the target folder.")
        sys.exit(2)
    # Backups
    shutil.copy2(init_py, init_py.with_suffix(".py.bak"))
    shutil.copy2(manage_py, manage_py.with_suffix(".bak"))
    # Patch files
    patch_init_py(init_py)
    patch_manage_py(manage_py)
    ensure_requirements(project)
    print("Patched successfully. Backups saved as .bak files.")

if __name__ == "__main__":
    main()
