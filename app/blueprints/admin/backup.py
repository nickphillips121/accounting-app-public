import os
import io
import gzip
import hashlib
from datetime import datetime
from pathlib import Path

from flask import Blueprint, render_template, request, send_file, redirect, url_for, flash, current_app
from sqlalchemy.engine.url import make_url

from ...extensions import db

bp = Blueprint('admin_backup', __name__, url_prefix='/admin')

def _now_stamp():
    return datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")

def _backup_dir():
    cfg = current_app.config.get("BACKUP_DIR")
    if cfg:
        p = Path(cfg); p.mkdir(parents=True, exist_ok=True); return p
    inst = Path(current_app.instance_path); p = inst / "backups"; p.mkdir(parents=True, exist_ok=True); return p

def _sha256(b: bytes) -> str:
    import hashlib; h = hashlib.sha256(); h.update(b); return h.hexdigest()

def _sqlite_backup_bytes(sqlite_path: Path) -> bytes:
    import sqlite3, tempfile
    src = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
    try:
        with tempfile.NamedTemporaryFile(delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            dst = sqlite3.connect(tmp_path)
            with dst: src.backup(dst)
            raw = tmp_path.read_bytes()
        finally:
            try: dst.close()
            except Exception: pass
            tmp_path.unlink(missing_ok=True)
    finally:
        src.close()
    buf = io.BytesIO()
    with gzip.GzipFile(filename=sqlite_path.name.encode(), mode="wb", fileobj=buf, compresslevel=9) as gz:
        gz.write(raw)
    return buf.getvalue()

def _detect_sqlite_path():
    url = make_url(current_app.config["SQLALCHEMY_DATABASE_URI"])
    if not url.drivername.startswith("sqlite"):
        return None
    db_path = url.database
    if not db_path or db_path == ":memory:":
        return None
    if not os.path.isabs(db_path):
        db_path = os.path.join(current_app.instance_path, db_path)
    return Path(db_path).resolve()

def _list_backups(dirpath: Path):
    items = []
    for p in sorted(dirpath.glob("*.sqlite.gz"), key=lambda x: x.name, reverse=True):
        sha = p.with_suffix(p.suffix + ".sha256")
        items.append(dict(name=p.name, size=p.stat().st_size, sha256=sha.read_text().strip() if sha.exists() else None))
    return items

def _apply_retention(dirpath: Path, keep:int):
    files = sorted(dirpath.glob("*.sqlite.gz"), key=lambda x: x.name, reverse=True)
    for f in files[keep:]:
        f.unlink(missing_ok=True)
        (dirpath / (f.name + ".sha256")).unlink(missing_ok=True)
        (dirpath / (f.name + ".json")).unlink(missing_ok=True)

@bp.route('/admin/backup', methods=['GET','POST'])
def backup_page():
    bdir = _backup_dir()
    retention = int(current_app.config.get("BACKUP_KEEP", 30))
    sqlite_path = _detect_sqlite_path()

    if request.method == 'POST':
        if sqlite_path is None:
            flash("Only SQLite in-app backup is supported. Use CLI for Postgres/MySQL.", "error")
            return redirect(url_for('admin_backup.backup_page'))
        try:
            blob = _sqlite_backup_bytes(sqlite_path)
            stamp = _now_stamp()
            fname = f"backup_{stamp}.sqlite.gz"
            out = bdir / fname; out.write_bytes(blob)
            (bdir / (fname + ".sha256")).write_text(_sha256(blob))
            (bdir / (fname + ".json")).write_text(__import__("json").dumps({"created": stamp, "engine":"sqlite","source":str(sqlite_path)}, indent=2))
            _apply_retention(bdir, retention)
            flash(f"Backup created: {fname}", "success")
        except Exception as ex:
            current_app.logger.exception("Backup failed")
            flash(f"Backup failed: {ex}", "error")
        return redirect(url_for('admin_backup.backup_page'))

    return render_template('admin_backup.html',
                           backups=_list_backups(bdir),
                           backup_dir=str(bdir),
                           retention=retention,
                           engine="sqlite" if sqlite_path else "other",
                           db_path=str(sqlite_path) if sqlite_path else None)

@bp.route('/admin/backup/download/<name>')
def backup_download(name):
    p = _backup_dir() / name
    if not p.exists() or not p.is_file():
        flash("Backup not found.", "error")
        return redirect(url_for('admin_backup.backup_page'))
    return send_file(p, as_attachment=True, download_name=name)
