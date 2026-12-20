from datetime import datetime

import pytest
from sqlalchemy.orm import Session, sessionmaker

from retail_ops_agent.db.models import Base
from retail_ops_agent.db.seed import seed
from retail_ops_agent.db.session import make_engine

# Seeded relative to the real clock, because the MCP tools query "the last N days" from datetime.now().
NOW = datetime.now().replace(microsecond=0)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(scope="session")
def session_factory(tmp_path_factory) -> sessionmaker[Session]:
    db_path = tmp_path_factory.mktemp("db") / "test.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as session:
        seed(session, now=NOW)
    return factory


@pytest.fixture
def session(session_factory):
    with session_factory() as s:
        yield s


@pytest.fixture
def fresh_factory(tmp_path) -> sessionmaker[Session]:
    """A private database per test, for tests that change data (invoices, stock)."""
    engine = make_engine(f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s:
        seed(s, days=2, now=NOW)
    return factory
