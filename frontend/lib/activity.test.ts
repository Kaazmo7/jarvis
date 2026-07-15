import { describe, expect, it } from "vitest";
import { addActivityItem, addRunningTask, formatElapsed } from "./activity";
import type { ActivityResponse } from "./api";

const empty: ActivityResponse = { items: [], running_tasks: [], unread_count: 0 };

describe("activity state", () => {
  it("adds and deduplicates live items", () => {
    const item = { id: 1, kind: "timer", title: "Done", body: "Tea", severity: "success" as const, source_key: "timer:1", read_at: null, created_at: "2026-01-01" };
    const once = addActivityItem(empty, item);
    expect(once.unread_count).toBe(1);
    expect(addActivityItem(once, item)).toBe(once);
  });

  it("deduplicates running tasks", () => {
    const task = { id: 2, goal: "Research", origin: "chat", started_at: "2026-01-01" };
    const once = addRunningTask(empty, task);
    expect(addRunningTask(once, task)).toBe(once);
  });

  it("formats elapsed time", () => {
    expect(formatElapsed("2026-01-01T00:00:00Z", Date.parse("2026-01-01T01:02:03Z"))).toBe("1h 2m");
    expect(formatElapsed("2026-01-01 00:00:00", Date.parse("2026-01-01T00:00:09Z"))).toBe("9s");
  });
});
