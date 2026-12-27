# ruff: noqa: DTZ001 -- journal dates use local SQLite wall time
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from zhishi.agent.session_store import recover_interrupted
from zhishi.domain import models as m
from zhishi.infra import backup
from zhishi.infra.database import create_all, make_engine

FILE = "合同_2026.pdf"
DATA = b"%PDF" + bytes(range(256)) * 4600
MD = "## 归档\n保留手动修改的表格"
SECRET = "DO-NOT-COPY-LOCAL-SETTING"


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "数据 空间" / "v2"
    engine = make_engine(root / "backend.db")
    create_all(engine)
    (root / "attachments").mkdir()
    (root / "attachments" / FILE).write_bytes(DATA)
    (root / "attachments" / (FILE + ".md")).write_text(MD, encoding="utf8")
    (root / "attachments" / "unregistered").write_text(SECRET)
    (root / "logs").mkdir()
    (root / "logs" / "app.log").write_text(SECRET)
    try:
        with Session(engine, expire_on_commit=False) as db:
            file = m.LibraryFile(id=14, original_name="合同.pdf", storage_path="attachments\\" + FILE,
                                 size=len(DATA), content_sha256=hashlib.sha256(DATA).hexdigest(),
                                 md_status="done", deleted_at=datetime(2026, 9, 1))
            db.add_all([m.Task(id=2, title="校对", files=[file]),
                        m.LibraryFile(id=22, original_name="项目", resource_type="link",
                                      storage_path="zhishi:web-snapshot:1",
                                      source_url="https://example.com/"),
                        m.AIConversation(id=3, title="上下文"),
                        m.AIConfig(id=5, name="本机", provider_kind="openai_compat", model="a",
                                   base_url=SECRET, api_key_ref=SECRET, enabled=True),
                        m.AISkill(id=7, name="制表"), m.AppSetting(key="ui.theme", value="light")])
            db.commit()
            yield root, db
    finally:
        engine.dispose()


def read_copy(folder, result):
    return folder / result["id"] / "v2"


def test_backup_finishes_open_pause_but_original_stays_paused(library, tmp_path):
    from zhishi.domain.focus.timeline import encode, pauses

    root, db = library
    start = datetime.now().astimezone().replace(tzinfo=None) - timedelta(hours=1)
    paused = start + timedelta(minutes=13, seconds=12)
    log = m.TimeLog(started_at=start, pauses_json=encode([(paused, None)]))
    db.add(log)
    db.commit()
    result = backup.create_backup(root, tmp_path)
    copy = read_copy(root.parent, backup.restore_copy(root.parent, Path(result["path"])))
    engine = make_engine(copy / "backend.db")
    try:
        with Session(engine) as other:
            saved = other.get(m.TimeLog, log.id)
            assert saved.minutes == 13
            assert pauses(saved.pauses_json) == [(paused, saved.ended_at)]
            assert saved.ended_at == datetime.fromisoformat(result["createdAt"]).replace(tzinfo=None)
    finally:
        engine.dispose()
    db.refresh(log)
    assert log.ended_at is None and pauses(log.pauses_json) == [(paused, None)]


def test_restore_232_timer_before_pause_column_existed(library, tmp_path):
    root, db = library
    db.add(m.TimeLog(started_at=datetime(2025, 1, 1, 13),
                     ended_at=datetime(2025, 1, 1, 13, 25), minutes=25))
    db.commit()
    path = Path(backup.create_backup(root, tmp_path)["path"])
    with ZipFile(path) as src:
        files = {name: src.read(name) for name in src.namelist()}
    manifest = json.loads(files["manifest.json"])
    manifest["version"] = "2.32.0"
    files["manifest.json"] = json.dumps(manifest).encode()
    key = "tables/time_logs.jsonl"
    lines = [json.loads(row) for row in files[key].splitlines()]
    column = lines[0].index("pauses_json")
    for row in lines:
        row.pop(column)
    files[key] = b"".join(backup._line(row) for row in lines)
    with ZipFile(path, "w") as out:
        for name, data in files.items():
            out.writestr(name, data)
    copy = read_copy(root.parent, backup.restore_copy(root.parent, path))
    with closing(sqlite3.connect(copy / "backend.db")) as db_copy:
        assert db_copy.execute("SELECT minutes,pauses_json FROM time_logs").fetchone() == (25, "[]")


def test_round_trip_open_wal_and_relationships(library, tmp_path):
    root, db = library
    stamp = datetime(2026, 9, 1, 13, 2, 44, 23567)
    db.add_all([m.Task(id=6, title="下一期", next_task_id=2),
                m.JournalEntry(date=stamp.date(), content="已保存\n第二行", updated_at=stamp),
                m.JournalDraft(date=stamp.date(), content="改到这里", base_updated_at=stamp),
                m.AIWorkspace(surface="main", state_json='{"drafts":{"3":{"text":"草稿"}}}'),
                m.AISkillPackage(skill_id=7, archive=b"PK\xff\x00", fingerprint="hash",
                                 manifest_json="{}", source="upload"),
                m.AISkillResource(skill_id=7, source_file_id=14, name="旧版本", content="旧",
                                  source_revision="r1", id=341),
                m.AIUsageLog(config_id=5, provider="本地", model="a", total_tokens=234)])
    db.commit()
    db.delete(db.get(m.AISkillResource, 341))
    db.commit()
    db.execute(text("UPDATE tasks SET title='尚未提交' WHERE id=2"))
    assert (root / "backend.db-wal").stat().st_size > 0
    result = backup.create_backup(root, tmp_path)
    db.rollback()
    archive = Path(result["path"])
    assert archive.parent == tmp_path and archive.stat().st_size == result["size"]
    assert result["counts"]["files"] == 1
    assert result["counts"]["library_files"] == result["counts"]["tasks"] == 2
    assert result["counts"]["journal_drafts"] == result["counts"]["journal_entries"] == 1
    info = backup.restore_copy(root.parent, archive)
    assert result["counts"] == info["counts"]
    copy = read_copy(root.parent, info)
    assert json.loads((copy.parent / "backup-info.json").read_bytes()) == info
    assert (copy / "attachments" / FILE).read_bytes() == DATA
    assert (copy / "attachments" / (FILE + ".md")).read_text(encoding="utf8") == MD
    assert {p.name for p in (copy / "attachments").iterdir()} == {FILE, FILE + ".md"}
    assert not (copy / "logs").exists()
    engine = make_engine(copy / "backend.db")
    try:
        with Session(engine) as session:
            assert session.get(m.Task, 6).next_task_id == 2
            task = session.get(m.Task, 2)
            assert task.title == "校对" and task.files[0].deleted_at == datetime(2026, 9, 1)
            assert session.get(m.JournalDraft, stamp.date()).base_updated_at == stamp
            assert session.get(m.JournalEntry, 1).content == "已保存\n第二行"
            assert session.get(m.AISkillPackage, 7).archive == b"PK\xff\x00"
            assert session.get(m.AIUsageLog, 1).total_tokens == 234
            assert session.get(m.AIUsageLog, 1).config_id is None
            assert session.get(m.AppSetting, "ui.theme").value == "light"
            assert "草稿" in session.get(m.AIWorkspace, "main").state_json
            choice = m.AISkillResource(skill_id=7, source_file_id=14, name="新",
                                       content="新", source_revision="r2")
            session.add(choice)
            task.title = "只改副本"
            session.commit()
            assert choice.id == 342
            assert session.execute(text("PRAGMA foreign_key_check")).all() == []
    finally:
        engine.dispose()
    db.expire_all()
    assert db.get(m.Task, 2).title == "校对"
    second = backup.restore_copy(root.parent, archive)
    assert second["id"] != info["id"] and copy.exists()
    assert db.get(m.AIConfig, 5).enabled


def test_snapshot_stays_consistent_while_another_window_commits(library, tmp_path, monkeypatch):
    root, db = library
    original = backup._export_table

    def while_exporting(conn, out, name, columns, at):
        if name == "tasks":
            db.add(m.JournalEntry(date=date(2026, 11, 1), content="较晚的修改"))
            db.add(m.Task(title="较晚的任务"))
            db.commit()
        return original(conn, out, name, columns, at)

    monkeypatch.setattr(backup, "_export_table", while_exporting)
    result = backup.create_backup(root, tmp_path)
    assert result["counts"]["tasks"] == 1 and result["counts"]["journal_entries"] == 0
    assert db.query(m.Task).count() == 2 and db.query(m.JournalEntry).count() == 1


def test_omit_machine_settings_expire_approval_and_stop_only_copy(library, tmp_path):
    root, db = library
    started = datetime.now().astimezone().replace(tzinfo=None) - timedelta(minutes=8, seconds=3)
    db.add_all([m.MCPServer(name="工具", command=SECRET, headers_json=SECRET, env_json=SECRET,
                            trusted=True, enabled=True),
                m.AIToolGrant(tool_name="mcp__1__read", arg_pattern=SECRET),
                m.AIConversationFolder(conversation_id=3, root_path=SECRET, label="目录"),
                m.FolderFileChunk(folder_id=1, rel_path="text", mtime=0, size=30,
                                  line_start=1, line_end=3, content=SECRET),
                m.AIRun(run_id="approval", conversation_id=3, status="awaiting_approval"),
                m.AIPendingAction(run_id="approval", conversation_id=3, tool_call_id="abc",
                                  tool_name="write_journal", grant_token=SECRET, status="confirmed"),
                m.AIMessage(conversation_id=3, role="assistant",
                            display_json='{"run_id":"approval","status":"awaiting_approval"}'),
                m.AppSetting(key="agent_autonomy", value="autonomous"),
                m.AppSetting(key="feature_autopilot_enabled", value="true"),
                m.ResearchProject(id=4, title="资料", spec_json="{}", original_payload="{}"),
                m.TimeLog(started_at=started)])
    for key in ("web_services_tavily_key_ref", "web_services_mcp_bindings", "web_services_config",
                "vision_mcp_config", "ocr_model_config", "future_local_config"):
        db.add(m.AppSetting(key=key, value=SECRET))
    db.commit()
    db.add(m.ResearchWatch(project_id=4, enabled=True, config_json='{"enabled":true}',
                           active_token=SECRET, next_run_at=started, heartbeat_at=started))
    db.commit()
    db.add(m.ResearchWatchRun(project_id=4, token="run", config_json="{}"))
    db.commit()
    result = backup.create_backup(root, tmp_path)
    path = Path(result["path"])
    with ZipFile(path) as archive:
        assert all(SECRET.encode() not in archive.read(info) for info in archive.infolist())
    copy = read_copy(root.parent, backup.restore_copy(root.parent, path))
    engine = make_engine(copy / "backend.db")
    try:
        with Session(engine) as session:
            assert session.get(m.AIConfig, 5) is None
            assert session.query(m.MCPServer).count() == session.query(m.AIToolGrant).count() == 0
            assert session.query(m.AIConversationFolder).count() == 0
            assert session.query(m.FolderFileChunk).count() == 0
            assert session.get(m.AIPendingAction, 1).status == "expired"
            assert session.get(m.AppSetting, "agent_autonomy") is None
            assert session.get(m.AppSetting, "feature_autopilot_enabled") is None
            assert not session.get(m.ResearchWatch, 4).enabled
            assert json.loads(session.get(m.ResearchWatch, 4).config_json)["enabled"] is False
            assert session.get(m.ResearchWatchRun, 1).status == "interrupted"
            assert session.get(m.TimeLog, 1).minutes == 8
            assert session.get(m.TimeLog, 1).ended_at == datetime.fromisoformat(
                result["createdAt"]).replace(tzinfo=None)
            assert recover_interrupted(session) == 1
            assert session.get(m.AIRun, "approval").status == "interrupted"
            assert "interrupted" in session.get(m.AIMessage, 1).display_json
    finally:
        engine.dispose()
    db.expire_all()
    assert db.get(m.TimeLog, 1).ended_at is None
    assert db.get(m.AIPendingAction, 1).status == "confirmed"
    assert db.get(m.ResearchWatch, 4).enabled
    assert db.get(m.AIRun, "approval").status == "awaiting_approval"


@pytest.mark.parametrize("problem", ["file", "markdown", "hash"])
def test_problem_attachment_no_incomplete_backup(library, tmp_path, problem):
    root, db = library
    file = root / "attachments" / FILE
    if problem == "hash":
        file.write_bytes(DATA[::-1])
    elif problem == "markdown":
        file.with_name(FILE + ".md").unlink()
    else:
        file.unlink()
    with pytest.raises(backup.BackupError, match="#14"):
        backup.create_backup(root, tmp_path)
    assert list(tmp_path.iterdir()) == [root.parent]
    assert db.get(m.LibraryFile, 14).original_name == "合同.pdf"


@pytest.mark.parametrize("problem", ["wrong_hash", "truncated", "missing_md", "unsafe_path",
                                     "bad_count", "column", "foreign_key", "wrong_format", "extra"])
def test_invalid_zip_rejected_before_publication(library, tmp_path, problem, capsys):
    root, db = library
    result = backup.create_backup(root, tmp_path)
    path = Path(result["path"])
    with ZipFile(path) as archive:
        entries = {item.filename: archive.read(item) for item in archive.infolist()}
    if problem == "wrong_hash":
        entries["files/14"] = DATA[::-1]
    elif problem == "missing_md":
        del entries["files/14.md"]
    elif problem == "extra":
        entries["../escaped"] = b"x"
    elif problem == "unsafe_path":
        key = "tables/library_files.jsonl"
        rows = [json.loads(line) for line in entries[key].splitlines()]
        rows[1][rows[0].index("storage_path")] = r"attachments\..\..\escaped"
        entries[key] = "\n".join(json.dumps(row) for row in rows).encode()
    elif problem == "foreign_key":
        entries["tables/task_file.jsonl"] = b'["task_id","file_id"]\n[2,345]\n'
    elif problem == "column":
        entries["tables/tasks.jsonl"] = b'["bad field"]\n'
    elif problem == "bad_count" or problem == "wrong_format":
        manifest = json.loads(entries["manifest.json"])
        if problem == "bad_count":
            manifest["rows"]["tasks"] = 99
        else:
            manifest["format"] = "another-app"
        entries["manifest.json"] = json.dumps(manifest).encode()
    with ZipFile(path, "w") as archive:
        for key, content in entries.items():
            archive.writestr(key, content)
    if problem == "truncated":
        path.write_bytes(path.read_bytes()[:-10])
    with pytest.raises(SystemExit):
        backup.run_cli(root.parent, None, str(path))
    message = json.loads(capsys.readouterr().out)
    assert not message["ok"] and message["error"] and str(tmp_path) not in message["error"]
    assert list(root.parent.iterdir()) == [root]
    assert db.get(m.Task, 2).title == "校对"
    assert not list(tmp_path.rglob("escaped"))


def test_cli_round_trip_empty_and_careful_mode(library, tmp_path, capsys):
    root, db = library
    db.add(m.AppSetting(key="agent_autonomy", value="careful"))
    db.commit()
    backup.run_cli(root.parent, str(tmp_path), None)
    created = json.loads(capsys.readouterr().out)["result"]
    backup.run_cli(root.parent, None, created["path"])
    copied = json.loads(capsys.readouterr().out)["result"]
    dest = read_copy(root.parent, copied)
    with closing(sqlite3.connect(dest / "backend.db")) as conn:
        assert conn.execute("SELECT value FROM app_settings WHERE key='agent_autonomy'").fetchone() == ("careful",)
    assert copied["counts"] == created["counts"]
    assert copied["counts"]["journal_entries"] == 0
