"""All tests, including API and workers, use a disposable database and no real credentials."""

import os
import tempfile
from pathlib import Path

import pytest

TEMP_PARENT = Path(__file__).resolve().parents[2] / ".pytest_cache" / "databases"
TEMP_PARENT.mkdir(parents=True, exist_ok=True)
TEST_ROOT = tempfile.TemporaryDirectory(
    prefix="apis-tests-", dir=TEMP_PARENT, ignore_cleanup_errors=True
)
TEST_URL = (
    os.environ.get("APIS_TEST_DATABASE_URL")
    or f"sqlite:///{Path(TEST_ROOT.name).as_posix()}/test.db"
)
if not TEST_URL.startswith("sqlite"):
    from sqlalchemy.engine import make_url

    test_url = make_url(TEST_URL)
    if test_url.database != "apis_test" or test_url.host not in {
        "127.0.0.1",
        "localhost",
        "postgres",
    }:
        raise RuntimeError("Explicit test database must be local PostgreSQL named apis_test")
os.environ.update(
    DATABASE_URL=TEST_URL,
    ENVIRONMENT="test",
    APIS_API_KEY="test-only-admin-key-" + "a" * 40,
    APIS_SCOPED_KEYS="[]",
    GEMINI_API_KEY="",
    OPENAI_API_KEY="",
    ANTHROPIC_API_KEY="",
)

from backend.db.database import Base, SessionLocal, engine
from backend.main import app
from backend.models.models import PromptNamespace, PromptVersion
from backend.core.config import settings
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def isolate_database():
    assert (engine.dialect.name == "postgresql" and engine.url.database == "apis_test") or Path(
        engine.url.database
    ).resolve().is_relative_to(Path(TEST_ROOT.name).resolve())
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    app.dependency_overrides.clear()
    yield


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture
def db_session(db):
    return db


@pytest.fixture
def client():
    with TestClient(
        app,
        headers={"Authorization": f"Bearer {settings.APIS_API_KEY}"},
        raise_server_exceptions=False,
    ) as instance:
        yield instance


@pytest.fixture
def seed(db):
    namespace = PromptNamespace(
        name="support",
        constraints={"must_preserve": ["Never invent prices"]},
        iteration_policy={
            "provider": "openai",
            "min_signals": 3,
            "min_negative_rate": 0.2,
            "cooldown_hours": 0,
        },
    )
    db.add(namespace)
    db.commit()
    active = PromptVersion(
        namespace_id=namespace.id,
        version_string="v1",
        content="Baseline instructions",
        status="active",
    )
    db.add(active)
    db.commit()
    return namespace, active


@pytest.fixture
def anyio_backend():
    return "asyncio"


def pytest_sessionfinish(session, exitstatus):
    engine.dispose()
    TEST_ROOT.cleanup()
