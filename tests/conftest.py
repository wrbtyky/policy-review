from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

# API tests must never reuse the developer's local database.  Setting this at
# conftest import time happens before test modules import app.db/app.main.
_test_data_dir = Path(__file__).resolve().parents[1] / "tmp" / "pytest-databases"
_test_data_dir.mkdir(parents=True, exist_ok=True)
_database_path = (_test_data_dir / f"policy-review-{uuid4().hex}.db").as_posix()
os.environ["APP_DATABASE_URL"] = f"sqlite:///{_database_path}"
os.environ["APP_ENV"] = "development"
os.environ["APP_AUTH_DISABLED"] = "true"
