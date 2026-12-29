from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from .config import get_settings


@lru_cache
def engine() -> Engine:
    return create_engine(
        get_settings().sqlalchemy_url,
        pool_pre_ping=True,      # survive a database restart
        pool_size=10,
        max_overflow=10,
        connect_args={"connect_timeout": 5, "options": "-c timezone=UTC -c lock_timeout=10000"},
    )


@lru_cache
def factory() -> sessionmaker[Session]:
    return sessionmaker(engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """One database session per request. Routes commit themselves; anything left over is rolled back."""
    with factory()() as session:
        yield session


@contextmanager
def session_scope() -> Iterator[Session]:
    with factory()() as session:
        yield session
        session.commit()
