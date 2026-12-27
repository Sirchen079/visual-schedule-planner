from __future__ import annotations
from pathlib import Path
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from zhishi.domain.models import Base
from zhishi.infra.search_text import matches_formatted, question_text


def make_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_conn, _record):
        # SQLite 的 lower 仅支持 ASCII，检索与界面摘要均按 Unicode 转小写。
        dbapi_conn.create_function("search_lower", 1, lambda s: s.lower() if s else s, deterministic=True)
        dbapi_conn.create_function("matches_formatted", 2, matches_formatted, deterministic=True)
        dbapi_conn.create_function("question_text", 3, question_text, deterministic=True)
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    return engine


def create_all(engine: Engine) -> None:
    import zhishi.domain.models  # noqa: F401 确保表定义注册
    Base.metadata.create_all(engine)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
