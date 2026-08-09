// Milestone BE — pure date-grouping for the sidebar Recent list.

export type SessionEntry = { id: string; title: string; updated_at: string };
export type SessionGroup = { label: string; sessions: SessionEntry[] };

// SQLite CURRENT_TIMESTAMP is UTC without a zone suffix.
export function parseSessionTime(updatedAt: string): number {
  return Date.parse(updatedAt.replace(" ", "T") + "Z");
}

/** Bucket sessions into Today / Previous 7 days / Older by the viewer's local
 * calendar day. Input order (newest first) is preserved; empty groups are
 * dropped. */
export function groupSessions(sessions: SessionEntry[], now: Date = new Date()): SessionGroup[] {
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const startOfWeek = startOfToday - 7 * 24 * 60 * 60 * 1000;
  const groups: SessionGroup[] = [
    { label: "Today", sessions: [] },
    { label: "Previous 7 days", sessions: [] },
    { label: "Older", sessions: [] },
  ];
  for (const session of sessions) {
    const time = parseSessionTime(session.updated_at);
    if (time >= startOfToday) groups[0].sessions.push(session);
    else if (time >= startOfWeek) groups[1].sessions.push(session);
    else groups[2].sessions.push(session);
  }
  return groups.filter((group) => group.sessions.length > 0);
}
