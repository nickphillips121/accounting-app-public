import click
from app import create_app
from app.extensions import db
from werkzeug.security import generate_password_hash

app = create_app()

@click.group()
def cli():
    """Management commands for Personal Accounting app."""

@cli.command("create-user")
@click.option("--username", prompt=True)
def create_user(username):
    import getpass
    from app.models.user import User
    with app.app_context():
        if User.query.filter_by(username=username).first():
            click.echo(f"User '{username}' already exists.")
            raise SystemExit(1)
        pw1 = getpass.getpass("Password: ")
        pw2 = getpass.getpass("Repeat password: ")
        if pw1 != pw2:
            click.echo("Passwords do not match.")
            raise SystemExit(1)
        u = User(username=username, password_hash=generate_password_hash(pw1))
        db.session.add(u)
        db.session.commit()
        click.echo(f"Created user '{username}'.")

@cli.command("set-password")
@click.option("--username", prompt=True)
def set_password(username):
    import getpass
    from app.models.user import User
    with app.app_context():
        u = User.query.filter_by(username=username).first()
        if not u:
            click.echo(f"No such user '{username}'.")
            raise SystemExit(1)
        pw1 = getpass.getpass("New password: ")
        pw2 = getpass.getpass("Repeat new password: ")
        if pw1 != pw2:
            click.echo("Passwords do not match.")
            raise SystemExit(1)
        u.password_hash = generate_password_hash(pw1)
        db.session.commit()
        click.echo("Password updated.")

@cli.command("migrate")
def migrate():
    """Apply pragmatic DB migrations (e.g., add accounts.is_active)."""
    from sqlalchemy import text
    with app.app_context():
        with db.engine.connect() as conn:
            def has_column(table, col):
                rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
                cols = [r[1] for r in rows]
                return col in cols

            changed = False

            # Add accounts.is_active if missing
            if not has_column('accounts','is_active'):
                conn.execute(text("ALTER TABLE accounts ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1"))
                click.echo("Added accounts.is_active")
                changed = True

            if not changed:
                click.echo("No migrations needed.")

if __name__ == "__main__":
    cli()
