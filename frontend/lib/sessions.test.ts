import { describe, expect, it } from "vitest";
import { groupSessions, parseSessionTime } from "./sessions";

// A fixed local "now": 2026-07-16 15:00 local time.
const now = new Date(2026, 6, 16, 15, 0, 0);

// Build a SQLite-style UTC timestamp for a moment expressed in local time.
function utc(local: Date): string {
  return local.toISOString().slice(0, 19).replace("T", " ");
}

const entry = (id: string, local: Date) => ({ id, title: id, updated_at: utc(local) });

describe("parseSessionTime", () => {
  it("reads SQLite UTC timestamps", () => {
    expect(parseSessionTime("2026-07-16 12:00:00")).toBe(Date.parse("2026-07-16T12:00:00Z"));
  });
});

describe("groupSessions", () => {
  it("buckets by local calendar day", () => {
    const today = entry("today", new Date(2026, 6, 16, 0, 30));
    const yesterday = entry("yesterday", new Date(2026, 6, 15, 23, 30));
    const lastWeek = entry("last-week", new Date(2026, 6, 10, 12, 0));
    const old = entry("old", new Date(2026, 5, 1, 12, 0));

    const groups = groupSessions([today, yesterday, lastWeek, old], now);

    expect(groups.map((g) => g.label)).toEqual(["Today", "Previous 7 days", "Older"]);
    expect(groups[0].sessions.map((s) => s.id)).toEqual(["today"]);
    expect(groups[1].sessions.map((s) => s.id)).toEqual(["yesterday", "last-week"]);
    expect(groups[2].sessions.map((s) => s.id)).toEqual(["old"]);
  });

  it("drops empty groups", () => {
    const today = entry("only", new Date(2026, 6, 16, 9, 0));
    const groups = groupSessions([today], now);
    expect(groups).toEqual([{ label: "Today", sessions: [today] }]);
  });

  it("preserves input order inside a group", () => {
    const first = entry("first", new Date(2026, 6, 16, 14, 0));
    const second = entry("second", new Date(2026, 6, 16, 9, 0));
    const groups = groupSessions([first, second], now);
    expect(groups[0].sessions.map((s) => s.id)).toEqual(["first", "second"]);
  });

  it("returns nothing for no sessions", () => {
    expect(groupSessions([], now)).toEqual([]);
  });

  it("puts the 7-day boundary in Previous 7 days, not Older", () => {
    const boundary = entry("boundary", new Date(2026, 6, 9, 0, 0));
    const justPast = entry("just-past", new Date(2026, 6, 8, 23, 59));
    const groups = groupSessions([boundary, justPast], now);
    expect(groups.find((g) => g.label === "Previous 7 days")?.sessions.map((s) => s.id)).toEqual(["boundary"]);
    expect(groups.find((g) => g.label === "Older")?.sessions.map((s) => s.id)).toEqual(["just-past"]);
  });
});
