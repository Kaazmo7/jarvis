"""Milestone AY — durable activity recording plus live fan-out."""

import events
import memory


async def record(
    kind: str, title: str, body: str, severity: str, source_key: str
) -> dict:
    item, created = await memory.create_activity_item(
        kind, title, body, severity, source_key
    )
    if created:
        await events.publish({"type": "activity_created", "item": item})
    return item


async def record_task_result(result: dict) -> dict:
    status = result.get("status", "success")
    title = {
        "success": "Task completed",
        "warning": "Task needs attention",
        "error": "Task failed",
    }[status]
    goal = result.get("goal", "")
    if goal:
        title += f": {goal}"
    return await record(
        "task_result", title, result["content"], status,
        f"task_result:{result['id']}",
    )
