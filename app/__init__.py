from flask import Flask, redirect, url_for
from .config import Config
from werkzeug.security import generate_password_hash
from dotenv import load_dotenv
import os
from .extensions import db, login_manager
from sqlalchemy import text
from sqlalchemy.engine.url import make_url
from .models.base import register_models

def create_app():
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)

    load_dotenv()  # load .env if present

    app.config.from_object(Config)

    # --- Normalize SQLite path to live under instance/ ---
    uri = app.config.get("SQLALCHEMY_DATABASE_URI")
    if not uri:
        # fallback to your current pattern
        uri = os.environ.get("DATABASE_URL", "sqlite:///accounting.sqlite3")
        app.config["SQLALCHEMY_DATABASE_URI"] = uri

    url = make_url(app.config["SQLALCHEMY_DATABASE_URI"])
    if url.drivername.startswith("sqlite"):
        db_path = url.database or "accounting.sqlite3"
        # if it's relative, rewrite it to instance/
        if not os.path.isabs(db_path):
            db_path = os.path.join(app.instance_path, os.path.basename(db_path))
        app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{db_path}"


    db.init_app(app)
    login_manager.init_app(app)

    with app.app_context():
        register_models()
        db.create_all()

        # run pragmatic migrations safely
        bootstrap_migrations(app)

        # Seed a minimal chart of accounts if empty
        from .models.accounting import Account
        if not Account.query.first():
            seed_accounts = [
                ("1000","Cash","ASSET"),
                ("1100","Bank","ASSET"),
                ("1200","Investments","ASSET"),
                ("2000","Credit Card","LIABILITY"),
                ("3000","Owner's Equity","EQUITY"),
                ("4000","Income","INCOME"),
                ("5000","Expenses","EXPENSE"),
            ]
            for code,name,typ in seed_accounts:
                db.session.add(Account(code=code,name=name,type=typ,default_currency="GBP"))
            db.session.commit()
            print("[init] Seeded minimal chart of accounts.")


        # Seed a default single user if none exists
        from .models.user import User
        if not User.query.first():
            from werkzeug.security import generate_password_hash
            username = os.getenv("ADMIN_USERNAME")
            pwd_hash = os.getenv("ADMIN_PASSWORD_HASH")
            pwd_plain = os.getenv("ADMIN_PASSWORD")
            if username and (pwd_hash or pwd_plain):
                u = User(username=username,
                        password_hash=pwd_hash or generate_password_hash(pwd_plain))
                db.session.add(u); db.session.commit()
            else:
                # dev-only fallback (change via `python manage.py set-password`)
                u = User(username="admin", password_hash=generate_password_hash("admin"))
                db.session.add(u); db.session.commit()
                print("[init] Created dev user admin/admin (change immediately).")


        # register blueprints
        from .blueprints.auth.views import bp as auth_bp
        from .blueprints.core.views import bp as core_bp
        from .blueprints.reports.views import bp as reports_bp
        from .blueprints.registers.views import bp as registers_bp
        from .blueprints.investments.views import bp as inv_bp
        from .blueprints.admin.views import bp as admin_bp
        from .blueprints.fixed_assets.views import bp as fixed_assets_bp
        from .blueprints.settings.report_categories import bp as report_categories_bp
        from .blueprints.reports.financials import bp as financials_bp
        from .blueprints.admin.backup import bp as admin_backup_bp


        app.register_blueprint(auth_bp)
        app.register_blueprint(core_bp, url_prefix="/core")
        app.register_blueprint(reports_bp, url_prefix="/reports")
        app.register_blueprint(registers_bp, url_prefix="/registers")
        app.register_blueprint(inv_bp, url_prefix="/investments")
        app.register_blueprint(admin_bp, url_prefix="/admin")
        app.register_blueprint(fixed_assets_bp, url_prefix='/registers')
        app.register_blueprint(report_categories_bp)
        app.register_blueprint(financials_bp)
        app.register_blueprint(admin_backup_bp)


        @app.route("/")
        def index():
            return redirect(url_for("auth.login"))

    return app


def bootstrap_migrations(app):
    """One-time pragmatic migrations for SQLite (adds columns if missing)."""
    with app.app_context():
        with db.engine.connect() as conn:
            def has_column(table, col):
                rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
                cols = [r[1] for r in rows]
                return col in cols
            if not has_column('accounts','is_active'):
                conn.execute(text("ALTER TABLE accounts ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1"))

