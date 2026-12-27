"""Portable desktop backup. Only the CLI reads and writes archives, never the HTTP server.

Each table is a column header and JSON rows. Rebuild it with the installed schema
and bound values. A backup supplies neither SQL nor destination paths.
"""
from __future__ import annotations

import base64
import errno
import hashlib
import json
import re
import sqlite3
import tempfile
import zlib
from contextlib import closing
from datetime import datetime
from pathlib import Path, PureWindowsPath
from uuid import uuid4
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from sqlalchemy.exc import SQLAlchemyError

from zhishi import __version__
from zhishi.domain import settingsvc
from zhishi.domain.focus.timeline import finish
from zhishi.domain.library.service import LAST_REMOVED
from zhishi.domain.models import Base
from zhishi.infra.database import create_all, make_engine

_FORMAT = "zhishi-v2/1"
_LOCAL = {"ai_configs", "mcp_servers", "ai_tool_grants", "ai_conversation_folders",
          "folder_file_chunks"}
_TABLES = {name: list(table.columns.keys()) for name, table in Base.metadata.tables.items()
           if name not in _LOCAL}
_TABLES["sqlite_sequence"] = ["name", "seq"]
_PREFERENCES = (set(settingsvc.DEFAULTS) - {"feature_autopilot_enabled"}
                | {"ui.onboarding.v1", "ui.theme", "ui.chat_collapsed", "task_reminder_scan_at", LAST_REMOVED})
_SUMMARY = ("tasks", "events", "journal_entries", "journal_drafts", "ledger_entries",
            "ai_conversations", "habits", "goals", "research_projects", "library_files")


class BackupError(Exception):
    """Displayable failure without exception text, user paths or record contents."""


def _portable(name: str, row: dict, at: datetime) -> bool:
    """Apply the same rules on both sides. Permissions belong to a single data set."""
    if name == "app_settings":
        if row["key"] == "agent_autonomy":
            return row["value"] == "careful"
        return row["key"] in _PREFERENCES
    if name == "sqlite_sequence":
        return row["name"] in _TABLES and row["name"] != "sqlite_sequence"
    if name == "ai_usage_logs":
        row["config_id"] = None
    elif name == "ai_pending_actions":
        row["grant_token"] = ""
        if row["status"] in ("pending", "confirmed"):
            row.update(status="expired", resolved_at=str(at))
    elif name == "research_watches":
        config = json.loads(row["config_json"])
        config["enabled"] = False
        row.update(config_json=json.dumps(config, ensure_ascii=False), enabled=0,
                   next_run_at=None, active_token=None, heartbeat_at=None)
    elif name == "research_watch_runs" and row["status"] == "running":
        row.update(status="interrupted", finished_at=str(at))
    elif name == "time_logs" and row["ended_at"] is None:
        start = datetime.fromisoformat(row["started_at"])
        end = max(start, at)
        raw, minutes = finish(start, end, row["pauses_json"])
        row.update(ended_at=str(end), minutes=minutes, pauses_json=raw)
    return True


def _line(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def _table_name(name):
    return f"tables/{name}.jsonl"


def _export_table(db, archive, name, columns, at):
    count = 0
    fields = ",".join(f'"{key}"' for key in columns)
    with archive.open(_table_name(name), "w", force_zip64=True) as out:
        out.write(_line(columns))
        for values in db.execute(f'SELECT {fields} FROM "{name}"'):
            row = dict(zip(columns, values))
            if not _portable(name, row, at):
                continue
            if name == "ai_skill_packages":
                row["archive"] = base64.b64encode(row["archive"]).decode("ascii")
            out.write(_line(list(row.values())))
            count += 1
    return count


def _import_table(db, archive, name, columns, at, expected):
    with archive.open(_table_name(name)) as source:
        header = json.loads(next(source))
        legacy_timer = name == "time_logs" and header == [k for k in columns if k != "pauses_json"]
        if header != columns and not legacy_timer:
            raise BackupError("备份的数据结构与当前版本不一致，请使用创建备份的版本恢复。")

        def records():
            for line in source:
                values = json.loads(line)
                if not isinstance(values, list):
                    raise TypeError
                if legacy_timer:  # 2.32 的计时从未暂停。
                    values.insert(columns.index("pauses_json"), "[]")
                row = dict(zip(columns, values, strict=True))
                if not _portable(name, row, at):
                    raise ValueError
                if name == "ai_skill_packages":
                    row["archive"] = base64.b64decode(row["archive"], validate=True)
                yield tuple(row.values())

        if name == "sqlite_sequence":
            # Explicit ids may already have advanced these counters during import.
            db.execute("DELETE FROM sqlite_sequence")
        fields = ",".join(f'"{key}"' for key in columns)
        params = ",".join("?" for _ in columns)
        result = db.executemany(f'INSERT INTO "{name}" ({fields}) VALUES ({params})', records())
        if result.rowcount != expected:
            raise BackupError("备份中的记录数与清单不符，请换一份备份。")


def _files(db, root):
    folder = root / "attachments"
    if folder.resolve() != root.resolve() / "attachments":
        raise BackupError("资料库存储目录指向了其他位置，请先检查附件目录。")
    query = ("SELECT id,storage_path,size,content_sha256,md_status FROM library_files "
             "WHERE resource_type='file' ORDER BY id")
    for fid, stored, size, digest, status in db.execute(query):
        path = PureWindowsPath(stored)
        if (path.parent != PureWindowsPath("attachments") or path.is_reserved()
                or not re.fullmatch(r"[\w.\-]+", path.name) or path.name.endswith(".")):
            raise BackupError(f"资料 #{fid} 的文件路径不符合知时的存储格式。")
        file = folder / path.name
        yield fid, file, size, digest, status


def _copy(source, target, fid, size=None, digest=None):
    sha = hashlib.sha256()
    total = 0
    while block := source.read(1024 * 1024):
        target.write(block)
        sha.update(block)
        total += len(block)
    if (size is not None and total != size) or (digest and sha.hexdigest() != digest):
        raise BackupError(f"资料 #{fid} 的大小或内容不符，请检查原文件或换一份备份。")
    return sha.hexdigest()


def _export_files(db, root, archive):
    contents = {}
    for fid, file, size, digest, status in _files(db, root):
        for suffix in ("", ".md"):
            path = file.with_name(file.name + suffix)
            if suffix and status != "done" and not path.exists():
                continue
            if not path.is_file() or path.is_symlink():
                kind = "Markdown 副本" if suffix else "原文件"
                raise BackupError(f"资料 #{fid} 缺少{kind}，请在资料库或回收站核对后重试。")
            key = f"files/{fid}{suffix}"
            with path.open("rb") as source, archive.open(key, "w", force_zip64=True) as target:
                contents[key] = _copy(source, target, fid, None if suffix else size,
                                      None if suffix else digest)
    return contents


def _import_files(db, root, archive, contents):
    (root / "attachments").mkdir()
    remaining = set(contents)
    for fid, file, size, digest, status in _files(db, root):
        for suffix in ("", ".md"):
            key = f"files/{fid}{suffix}"
            if suffix and status != "done" and key not in contents:
                continue
            path = file.with_name(file.name + suffix)
            with archive.open(key) as source, path.open("xb") as target:
                checksum = _copy(source, target, fid, None if suffix else size, contents[key])
            if not suffix and digest and checksum != digest:
                raise BackupError(f"资料 #{fid} 与备份记录不一致，请换一份备份。")
            remaining.remove(key)
    if remaining:
        raise BackupError("备份的附件清单与资料库不一致。")


def _check(db):
    if db.execute("PRAGMA foreign_key_check").fetchone() or \
            db.execute("PRAGMA quick_check").fetchone() != ("ok",):
        raise BackupError("数据库的记录或关联不完整，请检查数据来源。")


def _summary(manifest, path):
    counts = {key: manifest["rows"][key] for key in _SUMMARY}
    counts["files"] = sum(not name.endswith(".md") for name in manifest["files"])
    return {"version": manifest["version"], "createdAt": manifest["createdAt"],
            "counts": counts, "size": path.stat().st_size}


def _close_approvals(db):
    # The normal startup recovery closes unresolved tool calls in the chat
    # history. A previous run already resumed by a child is historical.
    db.execute("""
        UPDATE ai_runs SET status = 'running'
        WHERE status = 'awaiting_approval'
          AND run_id IN (SELECT run_id FROM ai_pending_actions WHERE status = 'expired')
          AND json_extract(usage_json, '$.resumed_by_runs[0]') IS NULL
    """)


def create_backup(root: Path, folder: Path) -> dict:
    """Hold a single SQLite read snapshot including committed WAL changes."""
    uri = (root / "backend.db").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db, \
            tempfile.TemporaryDirectory(dir=folder) as temp:
        db.execute("BEGIN")
        db.execute("SELECT 1 FROM tasks LIMIT 1").fetchone()
        now = datetime.now().astimezone()
        at = now.replace(tzinfo=None)
        _check(db)
        archive = Path(temp) / "backup.zip"
        with ZipFile(archive, "x", compression=ZIP_DEFLATED, compresslevel=3) as out:
            rows = {name: _export_table(db, out, name, columns, at)
                    for name, columns in _TABLES.items()}
            files = _export_files(db, root, out)
            manifest = {"format": _FORMAT, "version": __version__, "createdAt": now.isoformat(),
                        "rows": rows, "files": files}
            out.writestr("manifest.json", _line(manifest))
        result = _summary(manifest, archive)
        target = folder / f"知时备份-{at:%Y%m%d-%H%M%S}-{uuid4().hex[:6]}.zip"
        archive.rename(target)
        return dict(result, path=str(target))


def restore_copy(home: Path, path: Path) -> dict:
    """Publish a new sibling of the original v2 directory only after all checks pass."""
    with ZipFile(path) as archive, tempfile.TemporaryDirectory(dir=home) as temp:
        if "manifest.json" not in archive.namelist():
            raise BackupError("所选 ZIP 缺少知时备份清单，请选择由知时生成的备份。")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") != _FORMAT or set(manifest["rows"]) != set(_TABLES):
            raise BackupError("备份格式与当前版本不一致，请使用创建备份的版本恢复。")
        at = datetime.fromisoformat(manifest["createdAt"]).replace(tzinfo=None)
        contents = manifest["files"]
        expected = {"manifest.json", *map(_table_name, _TABLES), *contents}
        if len(archive.infolist()) != len(expected) or set(archive.namelist()) != expected:
            raise BackupError("备份中的文件与清单不符，请换一份完整的备份。")
        copy = Path(temp) / "copy"
        root = copy / "v2"
        database = root / "backend.db"
        engine = make_engine(database)
        try:
            create_all(engine)
        finally:
            engine.dispose()
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("PRAGMA foreign_keys=OFF")
            for name, columns in _TABLES.items():
                _import_table(db, archive, name, columns, at, manifest["rows"][name])
            _close_approvals(db)
            _check(db)
            _import_files(db, root, archive, contents)
        result = _summary(manifest, path)
        now = datetime.now().astimezone()
        copy_id = f"恢复副本-{now:%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"
        result.update(id=copy_id, restoredAt=now.isoformat())
        (copy / "backup-info.json").write_bytes(_line(result))
        copy.rename(home / copy_id)
        return result


def run_cli(home: Path, create: str | None, restore: str | None):
    try:
        result = create_backup(home / "v2", Path(create)) if create else restore_copy(home, Path(restore))
        response = {"ok": True, "result": result}
    except BackupError as exc:
        response = {"ok": False, "error": str(exc)}
    except OSError as exc:
        error = ("磁盘空间不足，请腾出空间后重试。" if exc.errno == errno.ENOSPC else
                 "无法读写文件，请检查文件位置、目录权限和可用空间。")
        response = {"ok": False, "error": error}
    except (ValueError, TypeError, AttributeError, LookupError, StopIteration, OverflowError,
            BadZipFile, RuntimeError, zlib.error, sqlite3.Error, SQLAlchemyError):
        error = ("无法读取当前数据，请检查资料和数据库。" if create else
                 "无法还原这份备份，请检查文件是否完整、版本是否匹配。")
        response = {"ok": False, "error": error}
    print(json.dumps(response, ensure_ascii=True))
    if not response["ok"]:
        raise SystemExit(1)
