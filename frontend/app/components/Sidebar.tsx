"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import Overlay from "@/app/components/Overlay";
import { groupSessions } from "@/lib/sessions";
import { loadFlag, loadSize, saveFlag, saveSize } from "@/lib/layoutPrefs";

type Timer = { id: number; label: string; endsAt: string };
type Session = { id: string; title: string; updated_at: string };
type Props = {
  connected: boolean;
  timers: Timer[];
  queuedMsgs: string[];
  sessions: Session[];
  activeSessionId: string;
  unreadActivity: number;
  runningTasks: number;
  scheduledCount: number;
  dockedOrb?: ReactNode;
  onHelp: () => void;
  onActivity: () => void;
  onScheduled: () => void;
  onSelectSession: (id: string) => void;
  onNewChat: () => void;
  onRenameSession: (id: string, title: string) => void;
  onDeleteSession: (id: string) => void;
  onSearchSessions: (query: string) => Promise<Session[]>;
  onReclaimQueued: (index: number) => void;
  onSignOut: () => void;
};

function NavIcon({ kind }: { kind: "chat" | "settings" | "help" | "activity" | "scheduled" | "newchat" }) {
  if (kind === "newchat") return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4">
      <path d="M5 17.5 3.5 21l4-1.5A9 9 0 1 0 5 17.5Z" strokeLinecap="round" strokeLinejoin="round" />
      <path d="M12 9v6M9 12h6" strokeLinecap="round" />
    </svg>
  );
  if (kind === "scheduled") return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5l3 2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
  if (kind === "chat") return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4">
      <path d="M5 17.5 3.5 21l4-1.5A9 9 0 1 0 5 17.5Z" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
  if (kind === "settings") return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4">
      <circle cx="12" cy="12" r="3" />
      <path d="M19 12a7 7 0 0 0-.1-1l2-1.5-2-3.4-2.5 1a8 8 0 0 0-1.7-1L14.3 3h-4.6l-.4 3.1a8 8 0 0 0-1.7 1l-2.5-1-2 3.4 2 1.5a7 7 0 0 0 0 2l-2 1.5 2 3.4 2.5-1a8 8 0 0 0 1.7 1l.4 3.1h4.6l.4-3.1a8 8 0 0 0 1.7-1l2.5 1 2-3.4-2-1.5a7 7 0 0 0 .1-1Z" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
  if (kind === "help") return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4">
      <circle cx="12" cy="12" r="9" />
      <path d="M9.8 9a2.3 2.3 0 1 1 3.6 1.9c-.9.6-1.4 1-1.4 2.1M12 17h.01" strokeLinecap="round" />
    </svg>
  );
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 7 3 9H3c0-2 3-2 3-9Z" strokeLinejoin="round" /><path d="M9.5 20h5" strokeLinecap="round" /></svg>;
}

function PanelLeftIcon() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4" aria-hidden="true">
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M10 4v16" />
    </svg>
  );
}

// Milestone BL — icon-rail button styling for the collapsed sidebar.
function railClass(active: boolean): string {
  return `flex h-9 w-9 items-center justify-center rounded-lg transition-colors ${
    active ? "bg-cyan-400/[0.08] text-cyan-300" : "text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200"
  }`;
}

export default function Sidebar({ connected, timers, queuedMsgs, sessions, activeSessionId, unreadActivity, runningTasks, scheduledCount, dockedOrb, onHelp, onActivity, onScheduled, onSelectSession, onNewChat, onRenameSession, onDeleteSession, onSearchSessions, onReclaimQueued, onSignOut }: Props) {
  const [open, setOpen] = useState(false);
  // Milestone BL — VS Code-style sidebar: drag-resizable width, collapsible
  // to an icon rail, both persisted; Ctrl/Cmd+B toggles like an editor.
  const [width, setWidth] = useState(() => loadSize("jarvis.sidebarWidth", 190, 400, 240));
  const [collapsed, setCollapsed] = useState(() => loadFlag("jarvis.sidebarCollapsed"));
  const [resizing, setResizing] = useState(false);

  useEffect(() => {
    if (!resizing) return;
    const move = (event: PointerEvent) => {
      setWidth(Math.max(190, Math.min(400, event.clientX)));
    };
    const stop = () => setResizing(false);
    document.addEventListener("pointermove", move);
    document.addEventListener("pointerup", stop, { once: true });
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    return () => {
      document.removeEventListener("pointermove", move);
      document.removeEventListener("pointerup", stop);
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
  }, [resizing]);

  useEffect(() => { saveSize("jarvis.sidebarWidth", width); }, [width]);
  useEffect(() => { saveFlag("jarvis.sidebarCollapsed", collapsed); }, [collapsed]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "b") return;
      // Never steal the chord from text inputs or the terminal (Ctrl+B is
      // the tmux prefix — the shell owns it there).
      const target = event.target as HTMLElement | null;
      if (target?.closest("input, textarea, [contenteditable], .xterm")) return;
      event.preventDefault();
      setCollapsed((value) => !value);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);
  // Milestone BE — conversation management: search, inline rename, delete.
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<Session[] | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingValue, setEditingValue] = useState("");
  const cancelEditRef = useRef(false);
  const [confirmDelete, setConfirmDelete] = useState<Session | null>(null);

  // Debounced server-backed search — covers all sessions, not just the
  // 20-row Recent list. Clearing the query restores the grouped list
  // (updateQuery resets results so the effect never sets state directly).
  const updateQuery = (value: string) => {
    setQuery(value);
    if (!value.trim()) setResults(null);
  };
  useEffect(() => {
    const trimmed = query.trim();
    if (!trimmed) return;
    let stale = false;
    const timeout = window.setTimeout(async () => {
      try {
        const found = await onSearchSessions(trimmed);
        if (!stale) setResults(found);
      } catch { if (!stale) setResults([]); }
    }, 300);
    return () => { stale = true; window.clearTimeout(timeout); };
  }, [query, onSearchSessions]);
  // Milestone BD — route-driven active styling (the Chat entry was previously
  // hardcoded active, even on Settings).
  const pathname = usePathname();
  const navClass = (active: boolean) =>
    `relative flex min-h-11 items-center gap-3 rounded-lg px-3 py-2 transition-colors ${
      active
        ? "bg-cyan-400/[0.08] text-zinc-50 shadow-[inset_0_1px_0_rgba(255,255,255,0.04)] before:absolute before:inset-y-2 before:left-0 before:w-0.5 before:rounded-full before:bg-cyan-400 before:shadow-[0_0_8px_rgba(34,211,238,0.8)]"
        : "text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100"
    }`;
  // Re-render each second while timers count down (previously the chat page's
  // job — Settings renders this sidebar too now).
  const [, tick] = useState(0);
  useEffect(() => {
    if (timers.length === 0) return;
    const interval = setInterval(() => tick((value) => value + 1), 1000);
    return () => clearInterval(interval);
  }, [timers.length]);
  const renderSession = (session: Session) => {
    const displayTitle = session.title || "New conversation";
    if (editingId === session.id) {
      return (
        <input
          key={session.id}
          autoFocus
          value={editingValue}
          placeholder="New conversation"
          aria-label="Conversation title"
          onChange={(event) => setEditingValue(event.target.value)}
          onKeyDown={(event) => {
            // Esc cancels the rename only — never the chat page's global
            // Esc stream-interrupt (nor the mobile drawer) underneath.
            event.stopPropagation();
            if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); }
            else if (event.key === "Escape") { cancelEditRef.current = true; event.currentTarget.blur(); }
          }}
          onBlur={() => {
            const next = editingValue.trim();
            if (!cancelEditRef.current && next && next !== session.title) {
              onRenameSession(session.id, next);
              setResults((current) => current && current.map((s) => (s.id === session.id ? { ...s, title: next } : s)));
            }
            cancelEditRef.current = false;
            setEditingId(null);
          }}
          className="w-full min-h-11 rounded-lg border border-line bg-zinc-900 px-3 py-1.5 text-xs text-zinc-100 outline-none focus:border-zinc-600 sm:min-h-0"
        />
      );
    }
    return (
      <div key={session.id} className="group flex items-center">
        <button
          type="button"
          onClick={() => { setOpen(false); onSelectSession(session.id); }}
          aria-current={session.id === activeSessionId ? "true" : undefined}
          className={`min-w-0 flex-1 truncate rounded-lg px-3 py-1.5 text-left text-xs content-center min-h-11 sm:min-h-0 ${session.id === activeSessionId ? "bg-cyan-400/[0.08] text-zinc-100" : "text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100"}`}
        >
          {displayTitle}
        </button>
        <div className="flex shrink-0 items-center sm:opacity-0 sm:group-focus-within:opacity-100 sm:group-hover:opacity-100">
          <button
            type="button"
            aria-label={`Rename ${displayTitle}`}
            title="Rename"
            onClick={() => { cancelEditRef.current = false; setEditingValue(session.title); setEditingId(session.id); }}
            className="flex min-h-11 min-w-11 items-center justify-center rounded-md text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200 sm:min-h-0 sm:min-w-0 sm:h-6 sm:w-6"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-3.5 w-3.5"><path d="M16.5 4.5 19.5 7.5 8 19l-4 1 1-4L16.5 4.5Z" strokeLinecap="round" strokeLinejoin="round" /></svg>
          </button>
          {session.id !== "main" && (
            <button
              type="button"
              aria-label={`Delete ${displayTitle}`}
              title="Delete"
              onClick={() => { setOpen(false); setConfirmDelete(session); }}
              className="flex min-h-11 min-w-11 items-center justify-center rounded-md text-zinc-500 hover:bg-white/[0.06] hover:text-red-300 sm:min-h-0 sm:min-w-0 sm:h-6 sm:w-6"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-3.5 w-3.5"><path d="M4 7h16M9 7V5h6v2M6.5 7 7.5 20h9L17.5 7M10 11v5M14 11v5" strokeLinecap="round" strokeLinejoin="round" /></svg>
            </button>
          )}
        </div>
      </div>
    );
  };

  const content = (
    <aside className="flex h-full w-full flex-col border-r border-white/[0.06] bg-gradient-to-b from-[#0b0f16] to-[#080b11] px-3 py-3 text-zinc-300">
      <div className="flex h-10 items-center justify-between px-2">
        <span className="font-orbitron text-sm font-semibold tracking-[0.18em] text-zinc-100">
          JARVIS<span className="ml-1 inline-block h-1.5 w-1.5 rounded-full bg-cyan-400 align-middle shadow-[0_0_8px_rgba(34,211,238,0.9)]" aria-hidden="true" />
        </span>
        <button
          type="button"
          onClick={() => setCollapsed(true)}
          aria-label="Collapse sidebar"
          title="Collapse sidebar (Ctrl+B)"
          className="hidden h-7 w-7 items-center justify-center rounded-md text-zinc-600 hover:bg-white/[0.06] hover:text-zinc-200 sm:flex"
        >
          <PanelLeftIcon />
        </button>
        <button type="button" onClick={() => setOpen(false)} aria-label="Close navigation" className="flex min-h-11 min-w-11 items-center justify-center rounded-md text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200 sm:hidden">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4"><path d="m6 6 12 12M18 6 6 18" strokeLinecap="round" /></svg>
        </button>
      </div>
      {dockedOrb && <div className="my-2 flex justify-center">{dockedOrb}</div>}
      <nav className="mt-3 space-y-1 text-sm">
        <Link href="/" aria-current={pathname === "/" ? "page" : undefined} className={navClass(pathname === "/")}><NavIcon kind="chat" /> Chat</Link>
        <button type="button" onClick={() => { setOpen(false); onNewChat(); }} className="flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100">
          <NavIcon kind="newchat" /> New chat
        </button>
        <Link href="/settings" aria-current={pathname?.startsWith("/settings") ? "page" : undefined} className={navClass(Boolean(pathname?.startsWith("/settings")))}><NavIcon kind="settings" /> Settings</Link>
        <button type="button" onClick={() => { setOpen(false); onActivity(); }} className="flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100">
          <NavIcon kind="activity" /> <span className="flex-1">Activity</span>
          {runningTasks > 0 && <span className="rounded-full bg-cyan-950 px-1.5 py-0.5 text-[10px] text-cyan-300" aria-label={`${runningTasks} running tasks`}>{runningTasks}</span>}
          {unreadActivity > 0 && <span className="min-w-5 rounded-full bg-cyan-400 px-1.5 py-0.5 text-center text-[10px] font-semibold text-[#04121a] shadow-[0_0_10px_rgba(34,211,238,0.5)]" aria-label={`${unreadActivity} unread activity items`}>{unreadActivity > 99 ? "99+" : unreadActivity}</span>}
        </button>
        <button type="button" onClick={() => { setOpen(false); onScheduled(); }} className="flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100">
          <NavIcon kind="scheduled" /> <span className="flex-1">Scheduled</span>
          {scheduledCount > 0 && <span className="min-w-5 rounded-full bg-zinc-800 px-1.5 py-0.5 text-center text-[10px] text-zinc-300" aria-label={`${scheduledCount} scheduled items`}>{scheduledCount > 99 ? "99+" : scheduledCount}</span>}
        </button>
        <button type="button" onClick={() => { setOpen(false); onHelp(); }} className="flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-zinc-400 hover:bg-white/[0.04] hover:text-zinc-100">
          <NavIcon kind="help" /> What can Jarvis do?
        </button>
      </nav>

      <div className="mt-7 min-h-0 flex-1 space-y-6 overflow-y-auto px-1">
        {(sessions.length > 0 || query !== "") && (
          <section>
            <div className="relative mb-3">
              <input
                value={query}
                onChange={(event) => updateQuery(event.target.value)}
                onKeyDown={(event) => { if (event.key === "Escape" && query) { event.stopPropagation(); updateQuery(""); } }}
                placeholder="Search conversations"
                aria-label="Search conversations"
                className="w-full min-h-11 rounded-lg border border-line bg-black/30 px-3 py-1.5 pr-8 text-xs text-zinc-200 outline-none placeholder:text-zinc-600 focus:border-zinc-600 sm:min-h-0"
              />
              {query && (
                <button
                  type="button"
                  aria-label="Clear search"
                  onClick={() => updateQuery("")}
                  className="absolute right-1 top-1/2 flex h-6 w-6 -translate-y-1/2 items-center justify-center rounded-md text-zinc-500 hover:bg-white/[0.06] hover:text-zinc-200"
                >
                  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-3.5 w-3.5"><path d="m6 6 12 12M18 6 6 18" strokeLinecap="round" /></svg>
                </button>
              )}
            </div>
            {query.trim() ? (
              <div>
                <p className="mb-2 px-2 text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-600">Results</p>
                {results === null ? (
                  <p className="px-3 text-xs text-zinc-600">Searching…</p>
                ) : results.length === 0 ? (
                  <p className="px-3 text-xs text-zinc-600">No matches</p>
                ) : (
                  <div className="space-y-0.5">{results.map(renderSession)}</div>
                )}
              </div>
            ) : (
              groupSessions(sessions).map((group) => (
                <div key={group.label} className="mb-4 last:mb-0">
                  <p className="mb-2 px-2 text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-600">{group.label}</p>
                  <div className="space-y-0.5">{group.sessions.map(renderSession)}</div>
                </div>
              ))
            )}
          </section>
        )}
        {timers.length > 0 && (
          <section>
            <p className="mb-2 px-2 text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-600">Timers</p>
            <div className="space-y-1.5">
              {timers.map((timer) => {
                const remaining = Math.max(0, Math.floor((new Date(timer.endsAt).getTime() - Date.now()) / 1000));
                const mm = Math.floor(remaining / 60);
                const ss = String(remaining % 60).padStart(2, "0");
                return (
                  <div key={timer.id} className="surface-card rounded-lg px-3 py-2 text-xs text-zinc-300">
                    <div className="truncate text-zinc-500">{timer.label || "Timer"}</div>
                    <div className="mt-0.5 font-hudmono tabular-nums text-zinc-200">{mm}:{ss}</div>
                  </div>
                );
              })}
            </div>
          </section>
        )}
        {queuedMsgs.length > 0 && (
          <section>
            <p className="mb-2 px-2 text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-600">Queued</p>
            <div className="space-y-1.5">
              {queuedMsgs.map((message, index) => (
                <button key={`${index}-${message}`} type="button" onClick={() => onReclaimQueued(index)} title="Tap to edit — moves it back into the input" className="block min-h-11 w-full truncate surface-card rounded-lg px-3 py-2 text-left text-xs text-zinc-400 content-center transition-colors hover:border-cyan-500/30 hover:text-zinc-100 sm:min-h-0">
                  {message}
                </button>
              ))}
            </div>
          </section>
        )}
      </div>

      <div className="mt-3 border-t border-line pt-3">
        <div className="flex items-center gap-2 px-3 py-2 text-xs text-zinc-500">
          <span className={`h-1.5 w-1.5 rounded-full ${connected ? "bg-emerald-400" : "bg-amber-400"}`} />
          {connected ? "Connected" : "Connecting"}
        </div>
        <button type="button" onClick={onSignOut} className="min-h-11 w-full rounded-lg px-3 py-2 text-left text-xs text-zinc-500 hover:bg-zinc-800/70 hover:text-zinc-200">Sign out</button>
      </div>
    </aside>
  );

  return (
    <>
      <button type="button" onClick={() => setOpen(true)} aria-label="Open navigation" className="fixed left-3 top-3 z-30 flex min-h-11 min-w-11 items-center justify-center rounded-lg border border-line bg-zinc-900 text-zinc-300 shadow-lg sm:hidden">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-5 w-5"><path d="M4 7h16M4 12h16M4 17h16" strokeLinecap="round" /></svg>
      </button>
      {collapsed ? (
        <div className="hidden h-full w-12 shrink-0 flex-col items-center border-r border-white/[0.06] bg-gradient-to-b from-[#0b0f16] to-[#080b11] py-3 sm:flex">
          <button
            type="button"
            onClick={() => setCollapsed(false)}
            aria-label="Expand sidebar"
            title="Expand sidebar (Ctrl+B)"
            className="mb-2 flex h-9 w-9 items-center justify-center rounded-lg text-zinc-500 hover:bg-white/[0.06] hover:text-cyan-300"
          >
            <PanelLeftIcon />
          </button>
          <div className="mb-2 h-px w-6 bg-white/[0.08]" aria-hidden="true" />
          <Link href="/" aria-label="Chat" title="Chat" className={railClass(pathname === "/")}><NavIcon kind="chat" /></Link>
          <button type="button" onClick={onNewChat} aria-label="New chat" title="New chat" className={railClass(false)}><NavIcon kind="newchat" /></button>
          <Link href="/settings" aria-label="Settings" title="Settings" className={railClass(Boolean(pathname?.startsWith("/settings")))}><NavIcon kind="settings" /></Link>
          <button type="button" onClick={onActivity} aria-label="Activity" title="Activity" className={`relative ${railClass(false)}`}>
            <NavIcon kind="activity" />
            {(unreadActivity > 0 || runningTasks > 0) && (
              <span className="absolute right-1.5 top-1.5 h-1.5 w-1.5 rounded-full bg-cyan-400 shadow-[0_0_6px_rgba(34,211,238,0.9)]" aria-hidden="true" />
            )}
          </button>
          <button type="button" onClick={onScheduled} aria-label="Scheduled" title="Scheduled" className={railClass(false)}><NavIcon kind="scheduled" /></button>
          <button type="button" onClick={onHelp} aria-label="What can Jarvis do?" title="What can Jarvis do?" className={railClass(false)}><NavIcon kind="help" /></button>
          <span
            className={`mt-auto h-1.5 w-1.5 rounded-full ${connected ? "bg-emerald-400" : "bg-amber-400"}`}
            role="status"
            aria-label={connected ? "Connected" : "Connecting"}
            title={connected ? "Connected" : "Connecting"}
          />
        </div>
      ) : (
        <div className="relative hidden h-full shrink-0 sm:block" style={{ width }}>
          {content}
          <button
            type="button"
            aria-label="Resize sidebar"
            onPointerDown={(event) => { event.preventDefault(); setResizing(true); }}
            className="group absolute inset-y-0 right-0 z-10 w-1.5 cursor-col-resize"
          >
            <span className="absolute right-0 top-1/2 h-12 w-0.5 -translate-y-1/2 rounded-full bg-transparent transition-colors group-hover:bg-cyan-500" />
          </button>
        </div>
      )}
      <Overlay
        open={open}
        onClose={() => setOpen(false)}
        label="Navigation"
        backdropLabel="Close navigation"
        zClassName="z-40"
        className="sm:hidden"
        backdropClassName="bg-black/65"
        panelClassName="relative h-full w-[240px] shadow-2xl"
      >
        {content}
      </Overlay>
      <Overlay
        open={confirmDelete !== null}
        onClose={() => setConfirmDelete(null)}
        label="Delete conversation"
        backdropLabel="Cancel deleting conversation"
        className="flex items-center justify-center p-4"
        panelClassName="relative w-full max-w-sm rounded-2xl border border-line bg-zinc-950 p-5 shadow-2xl"
      >
        <p className="text-sm text-zinc-100">Delete &ldquo;{confirmDelete?.title || "New conversation"}&rdquo;?</p>
        <p className="mt-1.5 text-xs text-zinc-500">This permanently deletes the conversation and its history.</p>
        <div className="mt-4 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => setConfirmDelete(null)}
            className="min-h-11 rounded-lg border border-line px-4 py-2 text-xs text-zinc-300 hover:bg-zinc-800 sm:min-h-0"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => {
              const session = confirmDelete;
              setConfirmDelete(null);
              if (!session) return;
              onDeleteSession(session.id);
              setResults((current) => current && current.filter((s) => s.id !== session.id));
            }}
            className="min-h-11 rounded-lg bg-red-900/80 px-4 py-2 text-xs font-medium text-red-100 hover:bg-red-800 sm:min-h-0"
          >
            Delete
          </button>
        </div>
      </Overlay>
    </>
  );
}
