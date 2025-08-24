#!/usr/bin/env python3
import os, gzip, shutil, sys
from pathlib import Path
from sqlalchemy.engine.url import make_url
from app import create_app

def main():
    if os.environ.get("CONFIRM") != "I_UNDERSTAND":
        raise SystemExit("Refusing to restore without CONFIRM=I_UNDERSTAND.")
    if len(sys.argv) != 2: raise SystemExit("Provide a .sqlite.gz file to restore from.")
    src = Path(sys.argv[1]); if not src.exists(): raise SystemExit(f"Backup not found: {src}")
    app = create_app()
    with app.app_context():
        url = make_url(app.config["SQLALCHEMY_DATABASE_URI"])
        if not url.drivername.startswith("sqlite"): raise SystemExit("This helper restores SQLite only.")
        if url.database in (None, "", ":memory:"): raise SystemExit("Invalid SQLite destination.")
        dest = Path(url.database); dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".restoring")
        with gzip.open(src, "rb") as gz, open(tmp, "wb") as out: shutil.copyfileobj(gz, out)
        tmp.replace(dest); print(f"Restored {dest} from {src}")

if __name__ == "__main__": main()
