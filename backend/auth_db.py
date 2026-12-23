"""
APDASETU Authentication Database Layer (MySQL Primary via SQLAlchemy 2.0 ORM).

Kept completely separate from the existing PostgreSQL disaster-monitoring
database connection (`DATABASE_URL` / psycopg) so zero existing APDASETU
endpoints, tables, or queries are disturbed.

Environment variables:
  MYSQL_URL         - Primary MySQL SQLAlchemy URL, e.g.:
                      mysql+pymysql://user:password@host:3306/apdasetu?charset=utf8mb4
  AUTH_DATABASE_URL - Optional alias overriding MYSQL_URL (used for tests / custom MySQL host).
  MYSQL_HOST, MYSQL_PORT, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE
                    - Optional individual credentials if MYSQL_URL is not set as a single string.
"""

from __future__ import annotations

import os
from typing import Generator, Optional
from urllib.parse import quote_plus

from dotenv import load_dotenv
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

_ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
load_dotenv(_ENV_PATH)
load_dotenv()


class AuthBase(DeclarativeBase):
    """Declarative base for all APDASETU authentication ORM models."""


_engine: Optional[Engine] = None
_SessionLocal: Optional[sessionmaker[Session]] = None
_initialized_url: Optional[str] = None


def get_auth_database_url() -> str:
    """Resolve the MySQL SQLAlchemy connection URL strictly from environment variables."""
    direct_url = (os.getenv("AUTH_DATABASE_URL") or os.getenv("MYSQL_URL") or "").strip()
    if direct_url:
        # Normalize common bare mysql:// URLs to use PyMySQL driver automatically
        if direct_url.startswith("mysql://"):
            return "mysql+pymysql://" + direct_url[len("mysql://"):]
        return direct_url

    host = os.getenv("MYSQL_HOST", "").strip()
    user = os.getenv("MYSQL_USER", "").strip()
    password = os.getenv("MYSQL_PASSWORD", "")
    database = os.getenv("MYSQL_DATABASE", "apdasetu").strip()
    port = os.getenv("MYSQL_PORT", "3306").strip()

    if host and user:
        encoded_user = quote_plus(user)
        encoded_password = quote_plus(password)
        return (
            f"mysql+pymysql://{encoded_user}:{encoded_password}"
            f"@{host}:{port}/{database}?charset=utf8mb4"
        )

    return ""


def is_auth_db_configured() -> bool:
    return bool(get_auth_database_url())


def get_auth_engine() -> Engine:
    """Lazily create and cache the SQLAlchemy engine for MySQL."""
    global _engine, _SessionLocal, _initialized_url

    db_url = get_auth_database_url()
    if not db_url:
        raise RuntimeError(
            "MYSQL_URL (or MYSQL_HOST/MYSQL_USER/MYSQL_PASSWORD/MYSQL_DATABASE) is not configured."
        )

    if _engine is not None and _initialized_url == db_url:
        return _engine

    connect_args = {}
    if db_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
    elif db_url.startswith("mysql+pymysql://"):
        connect_args = {"connect_timeout": 10}
        # Support TLS-required managed MySQL providers (e.g. Aiven / PlanetScale / TiDB / Railway)
        if os.getenv("MYSQL_SSL_CA"):
            connect_args["ssl"] = {"ca": os.getenv("MYSQL_SSL_CA")}
        elif os.getenv("MYSQL_SSL_MODE", "").upper() == "REQUIRED":
            connect_args["ssl"] = {}

    engine_kwargs = {
        "pool_pre_ping": True,
        "connect_args": connect_args,
        "future": True,
    }
    if not db_url.startswith("sqlite"):
        engine_kwargs.update({
            "pool_recycle": 1800,
            "pool_size": 5,
            "max_overflow": 10,
        })

    _engine = create_engine(db_url, **engine_kwargs)
    _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False, future=True)
    _initialized_url = db_url
    return _engine


def init_auth_tables() -> bool:
    """
    Create auth tables if they do not exist (safe idempotent startup check).
    Returns True if initialized successfully, False if MYSQL_URL is unset or unreachable.
    """
    try:
        if not is_auth_db_configured():
            print("INFO: Auth MySQL database (MYSQL_URL) not configured yet. Skipping auth table init.")
            return False

        # Ensure models are imported so metadata includes all 6 auth tables
        try:
            from backend import auth_models  # noqa: F401
        except ImportError:
            import auth_models  # noqa: F401

        engine = get_auth_engine()
        AuthBase.metadata.create_all(bind=engine)
        print("APDASETU MySQL auth tables ready")
        return True
    except Exception as exc:
        print(f"WARNING: APDASETU auth MySQL tables could not be initialized: {exc}")
        return False


def check_auth_db_health() -> dict:
    """Return non-sensitive health status of the MySQL authentication database."""
    db_url = get_auth_database_url()
    if not db_url:
        return {"configured": False, "connected": False, "dialect": "mysql"}

    try:
        engine = get_auth_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"configured": True, "connected": True, "dialect": engine.dialect.name}
    except Exception as exc:
        return {
            "configured": True,
            "connected": False,
            "dialect": db_url.split(":", 1)[0],
            "error": str(exc)[:200],
        }


def get_auth_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a transactional SQLAlchemy Session for auth endpoints."""
    if not is_auth_db_configured():
        raise HTTPException(
            status_code=503,
            detail="Authentication database (MYSQL_URL) is not configured on the server yet.",
        )

    try:
        get_auth_engine()
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"Could not connect to MySQL authentication database: {exc}",
        )

    assert _SessionLocal is not None
    db = _SessionLocal()
    try:
        yield db
    finally:
        db.close()
