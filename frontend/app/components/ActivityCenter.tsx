"use client";

import { useEffect, useRef, useState } from "react";
import type { ActivityItem, RunningTask } from "@/lib/api";
import { formatElapsed } from "@/lib/activity";

type Props = {
  open: boolean;
  items: ActivityItem[];
  runningTasks: RunningTask[];
  currentStatus: string;
  onClose: () => void;
  onDismiss: (id: number) => void;
  onEnableNotifications: () => void;
};

const severityClass = {
  info: "bg-cyan-400", success: "bg-emerald-400",
  warning: "bg-amber-400", error: "bg-red-400",
};

export default function ActivityCenter({ open, items, runningTasks, currentStatus, onClose, onDismiss, onEnableNotifications }: Props) {
  const panelRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef<HTMLElement | null>(null);
  const [, tick] = useState(0);

  useEffect(() => {
    if (!open) return;
    returnFocusRef.current = document.activeElement as HTMLElement;
    panelRef.current?.querySelector<HTMLElement>("button")?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") { event.preventDefault(); onClose(); return; }
      if (event.key !== "Tab" || !panelRef.current) return;
      const focusable = [...panelRef.current.querySelectorAll<HTMLElement>('button, summary, [href], [tabindex]:not([tabindex="-1"])')].filter((el) => !el.hasAttribute("disabled"));
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      returnFocusRef.current?.focus();
    };
  }, [open, onClose]);

  useEffect(() => {
    if (!open || runningTasks.length === 0) return;
    const timer = window.setInterval(() => tick((value) => value + 1), 1000);
    return () => clearInterval(timer);
  }, [open, runningTasks.length]);

  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50" aria-hidden={false}>
      <button aria-label="Close activity" onClick={onClose} className="absolute inset-0 h-full w-full bg-black/55" />
      <div ref={panelRef} role="dialog" aria-modal="true" aria-labelledby="activity-title" className="absolute inset-y-0 right-0 flex w-full flex-col border-l border-line bg-sidebar shadow-2xl sm:w-[420px]">
        <header className="flex items-center justify-between border-b border-line px-5 py-4">
          <div><h2 id="activity-title" className="text-base font-medium text-zinc-100">Activity</h2><p className="mt-0.5 text-xs text-zinc-500">Work, reminders, and results</p></div>
          <button onClick={onClose} aria-label="Close activity" className="min-h-11 min-w-11 rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-white">✕</button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          <section aria-labelledby="current-status" className="surface-card p-4">
            <h3 id="current-status" className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">Current chat</h3>
            <p className="mt-2 flex items-center gap-2 text-sm text-zinc-200" role="status"><span className="h-2 w-2 rounded-full bg-cyan-400" />{currentStatus}</p>
          </section>
          {runningTasks.length > 0 && <section className="mt-5"><h3 className="px-1 text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">Running in background</h3><div className="mt-2 space-y-2">{runningTasks.map((task) => <div key={task.id} className="surface-card p-3"><p className="text-sm text-zinc-200">{task.goal}</p><p className="mt-1 font-hudmono text-[10px] text-zinc-500">{task.origin} · {formatElapsed(task.started_at)}</p></div>)}</div></section>}
          <section className="mt-5"><div className="flex items-center justify-between px-1"><h3 className="text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">Recent</h3><span className="text-[10px] text-zinc-600">{items.length} items</span></div>
            <div className="mt-2 space-y-2">{items.length === 0 ? <p className="surface-card p-5 text-center text-sm text-zinc-500">Nothing here yet.</p> : items.map((item) => <ActivityRow key={item.id} item={item} onDismiss={onDismiss} />)}</div>
          </section>
        </div>
        <footer className="border-t border-line p-4"><button type="button" onClick={onEnableNotifications} className="min-h-11 w-full rounded-lg border border-line bg-zinc-900 px-3 text-sm text-zinc-300 hover:bg-zinc-800">Enable desktop notifications</button></footer>
      </div>
    </div>
  );
}

function ActivityRow({ item, onDismiss }: { item: ActivityItem; onDismiss: (id: number) => void }) {
  return <details className="group surface-card"><summary className="flex min-h-12 cursor-pointer list-none items-center gap-3 px-3 py-2"><span className={`h-2 w-2 shrink-0 rounded-full ${severityClass[item.severity]}`} /><span className="min-w-0 flex-1"><span className="block truncate text-sm text-zinc-200">{item.title}</span><span className="font-hudmono text-[10px] text-zinc-600">{new Date(item.created_at.replace(" ", "T") + "Z").toLocaleString()}</span></span><span className="text-zinc-600 group-open:rotate-90">›</span></summary><div className="border-t border-line px-4 py-3"><p className="whitespace-pre-wrap text-sm leading-relaxed text-zinc-300">{item.body}</p><button type="button" onClick={() => onDismiss(item.id)} className="mt-3 min-h-11 rounded-lg px-3 text-xs text-zinc-500 hover:bg-zinc-800 hover:text-red-300">Dismiss</button></div></details>;
}
