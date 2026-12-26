from zhishi.domain.tasks import service as ts
from zhishi.domain.tasks.schemas import TaskCreate
from zhishi.domain import subtasks as st


def test_progress_sync_and_auto_complete(db):
    t = ts.create_task(db, TaskCreate(title="大任务"))
    a = st.create_subtask(db, t.id, title="步骤A")
    b = st.create_subtask(db, t.id, title="步骤B")
    st.update_subtask(db, t.id, a.id, done=True)
    assert ts.get_task(db, t.id).progress == 50
    st.update_subtask(db, t.id, b.id, done=True)
    got = ts.get_task(db, t.id)
    assert got.progress == 100 and got.status == "done" and got.completed_at is not None


def test_delete_resyncs(db):
    t = ts.create_task(db, TaskCreate(title="删子任务"))
    a = st.create_subtask(db, t.id, title="A")
    st.create_subtask(db, t.id, title="B")
    st.update_subtask(db, t.id, a.id, done=True)
    st.delete_subtask(db, t.id, a.id)
    assert ts.get_task(db, t.id).progress == 0  # 剩 1 个未完成


def test_add_to_completed_task_and_remove_last_step(db):
    t = ts.create_task(db, TaskCreate(title="准备汇报"))
    first = st.create_subtask(db, t.id, title="整理数据", estimated_minutes=30)
    st.update_subtask(db, t.id, first.id, done=True)
    second = st.create_subtask(db, t.id, title="核对结论")
    got = ts.get_task(db, t.id)
    assert (got.progress, got.status, got.completed_at) == (50, "doing", None)
    updated = st.update_subtask(db, t.id, first.id, title="核对数据", estimated_minutes=None)
    assert updated.estimated_minutes is None
    st.delete_subtask(db, t.id, second.id)
    assert ts.get_task(db, t.id).status == "done"
    st.delete_subtask(db, t.id, first.id)
    assert ts.get_task(db, t.id).progress == 0


def test_reopening_task_clears_completion_time(db):
    t = ts.create_task(db, TaskCreate(title="再次处理"))
    assert ts.update_task(db, t.id, status="done").completed_at
    assert ts.update_task(db, t.id, status="todo").completed_at is None
