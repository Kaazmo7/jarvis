import sqlite3

import memory


async def test_save_fact_then_get_facts_round_trip():
    await memory.save_fact("favorite_color", "blue")
    assert await memory.get_facts() == {"favorite_color": "blue"}


async def test_save_fact_upsert_overwrites_existing_value():
    await memory.save_fact("favorite_color", "blue")
    await memory.save_fact("favorite_color", "green")
    assert await memory.get_facts() == {"favorite_color": "green"}


async def test_forget_fact_removes_it():
    await memory.save_fact("temp", "x")
    await memory.forget_fact("temp")
    assert await memory.get_facts() == {}


async def test_save_message_then_get_history_round_trip():
    await memory.save_message("s1", "user", "hello")
    await memory.save_message("s1", "assistant", "hi there")
    history = await memory.get_history("s1")
    assert history == [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "hi there"},
    ]


async def test_get_history_is_scoped_to_session_id():
    await memory.save_message("s1", "user", "from s1")
    await memory.save_message("s2", "user", "from s2")
    assert await memory.get_history("s1") == [{"role": "user", "content": "from s1"}]


async def test_get_history_respects_limit_and_returns_most_recent():
    for i in range(5):
        await memory.save_message("s1", "user", f"message {i}")
    history = await memory.get_history("s1", limit=2)
    assert [m["content"] for m in history] == ["message 3", "message 4"]


async def test_get_history_with_times_round_trip():
    await memory.save_message("s1", "user", "hello")
    await memory.save_message("s1", "assistant", "hi there")
    history = await memory.get_history_with_times("s1")
    assert [(m["role"], m["content"]) for m in history] == [
        ("user", "hello"),
        ("assistant", "hi there"),
    ]
    assert all(m["created_at"] for m in history)


async def test_get_history_with_times_respects_limit_and_returns_most_recent():
    for i in range(5):
        await memory.save_message("s1", "user", f"message {i}")
    history = await memory.get_history_with_times("s1", limit=2)
    assert [m["content"] for m in history] == ["message 3", "message 4"]


async def test_get_messages_since_returns_only_newer_messages():
    await memory.save_message("s1", "user", "old")
    history = await memory.get_history("s1")
    cursor = (await memory.get_messages_since("s1", 0))[-1]["id"]
    await memory.save_message("s1", "user", "new")
    since = await memory.get_messages_since("s1", cursor)
    assert [m["content"] for m in since] == ["new"]


async def test_summary_round_trip_and_cursor():
    assert await memory.get_summary("s1") == ""
    assert await memory.get_summary_cursor("s1") == 0
    await memory.save_summary("s1", "User likes blue.", 5)
    assert await memory.get_summary("s1") == "User likes blue."
    assert await memory.get_summary_cursor("s1") == 5


async def test_backup_db_creates_readable_snapshot(tmp_path):
    await memory.save_fact("k", "v")
    dest = await memory.backup_db(tmp_path / "backups", keep=7)
    assert dest.exists()
    conn = sqlite3.connect(dest)
    try:
        rows = conn.execute("SELECT value FROM facts WHERE key = 'k'").fetchall()
    finally:
        conn.close()
    assert rows == [("v",)]


async def test_backup_db_retention_keeps_newest(tmp_path):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    # Pre-seed older snapshots with distinct, older timestamps.
    for i in range(9):
        (backup_dir / f"jarvis-20200101-0000{i:02d}.db").write_bytes(b"old")
    dest = await memory.backup_db(backup_dir, keep=3)
    remaining = sorted(backup_dir.glob("jarvis-*.db"))
    assert len(remaining) == 3
    # The fresh snapshot (today's date) is newest, so it survives the prune.
    assert dest in remaining
    assert remaining[-1] == dest


async def test_save_summary_upsert_overwrites():
    await memory.save_summary("s1", "First.", 5)
    await memory.save_summary("s1", "Second.", 10)
    assert await memory.get_summary("s1") == "Second."
    assert await memory.get_summary_cursor("s1") == 10


async def test_create_list_cancel_reminder():
    reminder_id = await memory.create_reminder("buy milk", "2026-01-01T09:00:00")
    reminders = await memory.list_reminders()
    assert reminders == [{"id": reminder_id, "message": "buy milk", "fire_at": "2026-01-01T09:00:00", "condition": ""}]

    assert await memory.cancel_reminder(reminder_id) is True
    assert await memory.list_reminders() == []
    assert await memory.cancel_reminder(reminder_id) is False


async def test_get_due_reminders_returns_and_marks_delivered_once():
    await memory.create_reminder("past due", "2000-01-01T00:00:00")
    await memory.create_reminder("far future", "2999-01-01T00:00:00")

    due = await memory.get_due_reminders()
    assert [r["message"] for r in due] == ["past due"]

    # Marked delivered in the same call that returned it — must not redeliver.
    assert await memory.get_due_reminders() == []
    remaining = await memory.list_reminders()
    assert [r["message"] for r in remaining] == ["far future"]


async def test_conditional_reminder_flow():
    reminder_id = await memory.create_reminder("umbrella", "2000-01-01T00:00:00", "it is raining")

    # Conditional reminders never come back from the unconditional path.
    assert await memory.get_due_reminders() == []

    # Returned without being marked delivered — caller decides.
    due = await memory.get_due_conditional_reminders()
    assert [r["id"] for r in due] == [reminder_id]
    assert due[0]["condition"] == "it is raining"
    assert [r["id"] for r in await memory.get_due_conditional_reminders()] == [reminder_id]

    # Requeued into the future → no longer due.
    await memory.requeue_reminder(reminder_id, "2999-01-01T00:00:00")
    assert await memory.get_due_conditional_reminders() == []

    # Due again and delivered → gone for good.
    await memory.requeue_reminder(reminder_id, "2000-01-01T00:00:00")
    await memory.mark_reminder_delivered(reminder_id)
    assert await memory.get_due_conditional_reminders() == []


async def test_create_and_get_due_briefings_delivers_once():
    await memory.create_briefing("Good morning, sir. Two meetings today.")
    due = await memory.get_due_briefings()
    assert [b["content"] for b in due] == ["Good morning, sir. Two meetings today."]
    # Marked delivered in the same call — must not redeliver.
    assert await memory.get_due_briefings() == []


async def test_create_list_complete_task():
    task_id = await memory.create_task("buy milk", "from the shop")
    tasks = await memory.list_tasks()
    assert tasks == [{"id": task_id, "title": "buy milk", "description": "from the shop", "status": "pending"}]

    assert await memory.complete_task(task_id) is True
    assert await memory.list_tasks() == []  # default=pending, now empty
    done = await memory.list_tasks(status="done")
    assert [t["title"] for t in done] == ["buy milk"]
    assert await memory.complete_task(task_id) is False  # already done → False


async def test_list_tasks_all_and_empty_description():
    t1 = await memory.create_task("task one")  # no description
    t2 = await memory.create_task("task two", "details")
    await memory.complete_task(t1)
    all_tasks = await memory.list_tasks(status="all")
    assert len(all_tasks) == 2
    pending = await memory.list_tasks()
    assert [t["title"] for t in pending] == ["task two"]


async def test_delete_task_removes_task(isolated_db):
    task_id = await memory.create_task("Delete me")
    deleted = await memory.delete_task(task_id)
    assert deleted is True
    tasks = await memory.list_tasks("all")
    assert not any(t["id"] == task_id for t in tasks)


async def test_delete_task_returns_false_for_missing_id(isolated_db):
    deleted = await memory.delete_task(99999)
    assert deleted is False


async def test_create_list_read_delete_note():
    await memory.create_note("shopping list", "milk, eggs, bread")
    notes = await memory.list_notes()
    assert [n["title"] for n in notes] == ["shopping list"]

    assert await memory.read_note("shopping list") == "milk, eggs, bread"

    # Upsert — same title overwrites body
    await memory.create_note("shopping list", "milk, eggs, bread, butter")
    assert await memory.read_note("shopping list") == "milk, eggs, bread, butter"

    assert await memory.delete_note("shopping list") is True
    assert await memory.list_notes() == []
    assert await memory.delete_note("shopping list") is False


async def test_read_note_not_found_returns_none():
    assert await memory.read_note("nonexistent") is None


async def test_create_list_get_update_delete_contact():
    assert await memory.create_contact("Alice", email="alice@example.com", relationship="friend") is True
    contacts = await memory.list_contacts()
    assert [c["name"] for c in contacts] == ["Alice"]
    assert contacts[0]["relationship"] == "friend"

    contact = await memory.get_contact("Alice")
    assert contact == {"name": "Alice", "email": "alice@example.com", "phone": "", "relationship": "friend", "notes": ""}

    assert await memory.update_contact("Alice", phone="555-1234") is True
    updated = await memory.get_contact("Alice")
    assert updated["phone"] == "555-1234"
    assert updated["email"] == "alice@example.com"  # unchanged

    assert await memory.delete_contact("Alice") is True
    assert await memory.list_contacts() == []
    assert await memory.delete_contact("Alice") is False


async def test_create_contact_duplicate_returns_false():
    await memory.create_contact("Bob")
    assert await memory.create_contact("Bob") is False


async def test_get_contact_not_found_returns_none():
    assert await memory.get_contact("Nobody") is None


async def test_log_tool_call_then_get_audit_log_round_trip():
    await memory.log_tool_call("web_search", "local", "", session_id="s")
    await memory.log_tool_call(
        "run_shell", "remote", "Run shell command: ls", status="blocked-remote", session_id="s"
    )
    entries = await memory.get_audit_log()

    assert len(entries) == 2
    # Most recent first.
    assert entries[0]["tool"] == "run_shell"
    assert entries[0]["origin"] == "remote"
    assert entries[0]["status"] == "blocked-remote"
    assert entries[0]["detail"] == "Run shell command: ls"
    assert entries[1]["tool"] == "web_search"
    assert entries[1]["status"] == "ran"  # default


async def test_get_audit_log_respects_limit():
    for i in range(5):
        await memory.log_tool_call(f"tool_{i}", "local", "")
    assert len(await memory.get_audit_log(limit=3)) == 3
