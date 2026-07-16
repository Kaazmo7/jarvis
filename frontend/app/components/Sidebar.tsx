"use client";

import { useEffect, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import Overlay from "@/app/components/Overlay";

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

export default function Sidebar({ connected, timers, queuedMsgs, sessions, activeSessionId, unreadActivity, runningTasks, scheduledCount, dockedOrb, onHelp, onActivity, onScheduled, onSelectSession, onNewChat, onReclaimQueued, onSignOut }: Props) {
  const [open, setOpen] = useState(false);
  // Milestone BD — route-driven active styling (the Chat entry was previously
  // hardcoded active, even on Settings).
  const pathname = usePathname();
  const navClass = (active: boolean) =>
    `flex min-h-11 items-center gap-3 rounded-lg px-3 py-2 ${active ? "bg-zinc-800/80 text-zinc-50" : "text-zinc-400 hover:bg-zinc-800/70 hover:text-zinc-100"}`;
  // Re-render each second while timers count down (previously the chat page's
  // job — Settings renders this sidebar too now).
  const [, tick] = useState(0);
  useEffect(() => {
    if (timers.length === 0) return;
    const interval = setInterval(() => tick((value) => value + 1), 1000);
    return () => clearInterval(interval);
  }, [timers.length]);
  const content = (
    <aside className="flex h-full w-[240px] flex-col border-r border-line bg-sidebar px-3 py-3 text-zinc-300">
      <div className="flex h-10 items-center justify-between px-2">
        <span className="font-orbitron text-sm font-semibold tracking-[0.18em] text-zinc-100">JARVIS</span>
        <button type="button" onClick={() => setOpen(false)} aria-label="Close navigation" className="flex min-h-11 min-w-11 items-center justify-center rounded-md text-zinc-500 hover:bg-zinc-800 hover:text-zinc-200 sm:hidden">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4"><path d="m6 6 12 12M18 6 6 18" strokeLinecap="round" /></svg>
        </button>
      </div>
      {dockedOrb && <div className="my-2 flex justify-center">{dockedOrb}</div>}
      <nav className="mt-3 space-y-1 text-sm">
        <Link href="/" aria-current={pathname === "/" ? "page" : undefined} className={navClass(pathname === "/")}><NavIcon kind="chat" /> Chat</Link>
        <button type="button" onClick={() => { setOpen(false); onNewChat(); }} className="flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-zinc-400 hover:bg-zinc-800/70 hover:text-zinc-100">
          <NavIcon kind="newchat" /> New chat
        </button>
        <Link href="/settings" aria-current={pathname?.startsWith("/settings") ? "page" : undefined} className={navClass(Boolean(pathname?.startsWith("/settings")))}><NavIcon kind="settings" /> Settings</Link>
        <button type="button" onClick={() => { setOpen(false); onActivity(); }} className="flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-zinc-400 hover:bg-zinc-800/70 hover:text-zinc-100">
          <NavIcon kind="activity" /> <span className="flex-1">Activity</span>
          {runningTasks > 0 && <span className="rounded-full bg-cyan-950 px-1.5 py-0.5 text-[10px] text-cyan-300" aria-label={`${runningTasks} running tasks`}>{runningTasks}</span>}
          {unreadActivity > 0 && <span className="min-w-5 rounded-full bg-zinc-100 px-1.5 py-0.5 text-center text-[10px] text-zinc-900" aria-label={`${unreadActivity} unread activity items`}>{unreadActivity > 99 ? "99+" : unreadActivity}</span>}
        </button>
        <button type="button" onClick={() => { setOpen(false); onScheduled(); }} className="flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-zinc-400 hover:bg-zinc-800/70 hover:text-zinc-100">
          <NavIcon kind="scheduled" /> <span className="flex-1">Scheduled</span>
          {scheduledCount > 0 && <span className="min-w-5 rounded-full bg-zinc-800 px-1.5 py-0.5 text-center text-[10px] text-zinc-300" aria-label={`${scheduledCount} scheduled items`}>{scheduledCount > 99 ? "99+" : scheduledCount}</span>}
        </button>
        <button type="button" onClick={() => { setOpen(false); onHelp(); }} className="flex min-h-11 w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-zinc-400 hover:bg-zinc-800/70 hover:text-zinc-100">
          <NavIcon kind="help" /> What can Jarvis do?
        </button>
      </nav>

      <div className="mt-7 min-h-0 flex-1 space-y-6 overflow-y-auto px-1">
        {sessions.length > 0 && (
          <section>
            <p className="mb-2 px-2 text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-600">Recent</p>
            <div className="space-y-0.5">
              {sessions.map((session) => (
                <button
                  key={session.id}
                  type="button"
                  onClick={() => { setOpen(false); onSelectSession(session.id); }}
                  aria-current={session.id === activeSessionId ? "true" : undefined}
                  className={`block min-h-11 w-full truncate rounded-lg px-3 py-1.5 text-left text-xs content-center sm:min-h-0 ${session.id === activeSessionId ? "bg-zinc-800/80 text-zinc-100" : "text-zinc-400 hover:bg-zinc-800/70 hover:text-zinc-100"}`}
                >
                  {session.title || "New conversation"}
                </button>
              ))}
            </div>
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
                  <div key={timer.id} className="rounded-lg border border-line bg-zinc-900 px-3 py-2 text-xs text-zinc-300">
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
                <button key={`${index}-${message}`} type="button" onClick={() => onReclaimQueued(index)} title="Tap to edit — moves it back into the input" className="block min-h-11 w-full truncate rounded-lg border border-line bg-zinc-900 px-3 py-2 text-left text-xs text-zinc-400 content-center hover:bg-zinc-800 hover:text-zinc-100 sm:min-h-0">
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
      <div className="hidden h-full shrink-0 sm:block">{content}</div>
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
    </>
  );
}
