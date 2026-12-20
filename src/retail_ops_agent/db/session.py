from functools import lru_cache
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from retail_ops_agent.config import get_settings

from .models import Base


def make_engine(database_url: str) -> Engine:
    if database_url.startswith("sqlite:///"):
        Path(database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return create_engine(database_url)


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(make_engine(get_settings().database_url), expire_on_commit=False)


def init_db(session_factory: sessionmaker[Session]) -> None:
    """Create tables. With SEED_DEMO_DATA on, load demo data into an empty database, or top up demo
    sales since the last run so the demo store's numbers stay current."""
    from .seed import seed_if_empty, top_up_demo_sales

    engine = session_factory.kw["bind"]
    Base.metadata.create_all(engine)
    if get_settings().seed_demo_data:
        with session_factory() as session:
            if not seed_if_empty(session):
                top_up_demo_sales(session)
