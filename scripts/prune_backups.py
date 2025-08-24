#!/usr/bin/env python3
import sys
from pathlib import Path
from app import create_app

def main():
    keep = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    app = create_app()
    with app.app_context():
        bdir = Path(app.config.get("BACKUP_DIR") or (Path(app.instance_path) / "backups"))
        files = sorted(bdir.glob("*.gz"), key=lambda p: p.name, reverse=True)
        for f in files[keep:]:
            f.unlink(missing_ok=True)
            (bdir / (f.name + ".sha256")).unlink(missing_ok=True)
            (bdir / (f.name + ".json")).unlink(missing_ok=True)
        print(f"Pruned, kept {keep} backups in {bdir}")

if __name__ == "__main__": main()
