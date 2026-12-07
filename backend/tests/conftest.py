"""pytest 引导：在导入 app 之前指定独立的临时 SQLite 仓库，避免污染默认运行库。"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

_DB_DIR = Path("/tmp/cb_pytest")
_DB_DIR.mkdir(parents=True, exist_ok=True)
_DB_PATH = _DB_DIR / "workbench.sqlite3"
for suffix in ("", "-wal", "-shm"):
    target = Path(str(_DB_PATH) + suffix)
    if target.exists():
        target.unlink()
shutil.rmtree(_DB_DIR / "runtime", ignore_errors=True)

os.environ.setdefault("WORKBENCH_DB", str(_DB_PATH))
os.environ.setdefault("APP_ENV", "test")
