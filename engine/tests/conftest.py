import os

# Unit tests use an in-memory SQLite DB; integration runs use Postgres via docker compose.
os.environ.setdefault("PROOFLINE_ENV", "test")
os.environ.setdefault("PROOFLINE_DATABASE_URL", "sqlite+pysqlite:///:memory:")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from test_pipeline import app_env  # noqa: F401  (shared with test_mailbox.py)

from app import db


@pytest.fixture
def session() -> Session:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    from app import models, spend  # noqa: F401  (registers tables)

    db.Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s
