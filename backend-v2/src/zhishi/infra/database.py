from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from zhishi.adapters.markdown_convert import sheet_text
from zhishi.domain.models import Base
from zhishi.infra.search_text import matches_formatted, material_score, question_text


def make_engine(db_path: Path) -> Engine:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_conn, _record):
        # SQLite 的 lower 仅支持 ASCII，检索与界面摘要均按 Unicode 转小写。
        dbapi_conn.create_function("search_lower", 1, lambda s: s.lower() if s else s, deterministic=True)
        dbapi_conn.create_function("matches_formatted", 2, matches_formatted, deterministic=True)
        dbapi_conn.create_function("question_text", 3, question_text, deterministic=True)
        dbapi_conn.create_function("material_score", -1, material_score, deterministic=True)
        dbapi_conn.create_function("sheet_text", 2, sheet_text, deterministic=True)
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    return engine


def create_all(engine: Engine) -> None:
    import zhishi.domain.models  # noqa: F401 确保表定义注册
    Base.metadata.create_all(engine)
    # 重新解析和扫描件逐页回填写入同一列。旧片段和版本必须一起失效，
    # 否则计划中已保存的引用可能仍通过旧索引的核对。
    with engine.begin() as conn:
        conn.exec_driver_sql("""
            CREATE TRIGGER IF NOT EXISTS invalidate_material_index
            AFTER UPDATE OF extracted_text, parse_status ON library_files
            BEGIN
                DELETE FROM material_chunks WHERE file_id = NEW.id;
                DELETE FROM material_indexes WHERE file_id = NEW.id;
            END
        """)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)
