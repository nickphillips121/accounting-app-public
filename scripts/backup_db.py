#!/usr/bin/env python3
import os, io, gzip, subprocess, shlex
from pathlib import Path
from datetime import datetime
from sqlalchemy.engine.url import make_url
from app import create_app

def now_stamp(): return datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")

def write(bdir: Path, name: str, blob: bytes):
    bdir.mkdir(parents=True, exist_ok=True)
    (bdir / name).write_bytes(blob)
    import hashlib, json
    h = hashlib.sha256(); h.update(blob)
    (bdir / (name + ".sha256")).write_text(h.hexdigest())
    (bdir / (name + ".json")).write_text(json.dumps({"created": now_stamp(), "file": name, "size": len(blob)}, indent=2))

def prune(bdir: Path, keep:int):
    files = sorted(bdir.glob("*.gz"), key=lambda p: p.name, reverse=True)
    for f in files[keep:]:
        f.unlink(missing_ok=True)
        (bdir / (f.name + ".sha256")).unlink(missing_ok=True)
        (bdir / (f.name + ".json")).unlink(missing_ok=True)

def sqlite_backup(db_path: Path) -> bytes:
    import sqlite3, tempfile
    src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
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
    finally: src.close()
    buf = io.BytesIO()
    with gzip.GzipFile(filename=db_path.name.encode(), mode="wb", fileobj=buf, compresslevel=9) as gz:
        gz.write(raw)
    return buf.getvalue()

def pg_dump_gz(url):
    cmd = f'pg_dump --no-owner --format=plain "{str(url)}"'
    proc = subprocess.run(cmd, shell=True, capture_output=True)
    if proc.returncode != 0: raise SystemExit(f"pg_dump failed: {proc.stderr.decode()}")
    buf = io.BytesIO()
    with gzip.GzipFile(filename="dump.sql".encode(), mode="wb", fileobj=buf, compresslevel=9) as gz: gz.write(proc.stdout)
    return buf.getvalue()

def mysql_dump_gz(url):
    parts = []
    if url.host: parts += ["-h", url.host]
    if url.port: parts += ["-P", str(url.port)]
    if url.username: parts += ["-u", url.username]
    if url.password: parts += [f"-p{url.password}"]
    parts += [url.database]
    cmd = "mysqldump " + " ".join(shlex.quote(p) for p in parts)
    proc = subprocess.run(cmd, shell=True, capture_output=True)
    if proc.returncode != 0: raise SystemExit(f"mysqldump failed: {proc.stderr.decode()}")
    buf = io.BytesIO()
    with gzip.GzipFile(filename="dump.sql".encode(), mode="wb", fileobj=buf, compresslevel=9) as gz: gz.write(proc.stdout)
    return buf.getvalue()

def main():
    app = create_app()
    with app.app_context():
        url = make_url(app.config["SQLALCHEMY_DATABASE_URI"])
        bdir = Path(app.config.get("BACKUP_DIR") or (Path(app.instance_path) / "backups"))
        keep = int(app.config.get("BACKUP_KEEP", 30))
        stamp = now_stamp()

        if url.drivername.startswith("sqlite"):
            if url.database in (None, "", ":memory:"):
                raise SystemExit("SQLite in-memory database cannot be backed up.")
            blob = sqlite_backup(Path(url.database)); name = f"backup_{stamp}.sqlite.gz"
        elif url.drivername.startswith("postgresql"):
            blob = pg_dump_gz(url); name = f"backup_{stamp}.pgsql.sql.gz"
        elif url.drivername.startswith("mysql"):
            blob = mysql_dump_gz(url); name = f"backup_{stamp}.mysql.sql.gz"
        else:
            raise SystemExit(f"Unsupported driver: {url.drivername}")
        write(bdir, name, blob); prune(bdir, keep); print(f"Wrote {name} to {bdir}")

if __name__ == "__main__": main()
