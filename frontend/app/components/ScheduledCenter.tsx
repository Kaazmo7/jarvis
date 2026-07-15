"use client";

import { useEffect, useRef, useState } from "react";
import type { ScheduledTask, UpcomingReminder, UpcomingTimer } from "@/lib/api";

type Props = {
  open: boolean;
  reminders: UpcomingReminder[];
  schedules: ScheduledTask[];
  timers: UpcomingTimer[];
  onClose: () => void;
  onCancelReminder: (id: number) => void;
  onToggleSchedule: (id: number, enabled: boolean) => void;
  onDeleteSchedule: (id: number) => void;
};

// Reminders/schedules store a local ISO string ("2026-07-15T17:30:00"); render
// it in the viewer's locale. Timers count down against wall-clock instead.
function formatAt(iso: string): string {
  const parsed = new Date(iso.includes("T") ? iso : iso.replace(" ", "T"));
  return Number.isNaN(parsed.getTime()) ? iso : parsed.toLocaleString();
}

function countdown(endsAt: string): string {
  const remaining = Math.max(0, Math.floor((new Date(endsAt).getTime() - Date.now()) / 1000));
  const mm = Math.floor(remaining / 60);
  const ss = String(remaining % 60).padStart(2, "0");
  return `${mm}:${ss}`;
}

export default function ScheduledCenter({ open, reminders, schedules, timers, onClose, onCancelReminder, onToggleSchedule, onDeleteSchedule }: Props) {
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
    if (!open || timers.length === 0) return;
    const timer = window.setInterval(() => tick((value) => value + 1), 1000);
    return () => clearInterval(timer);
  }, [open, timers.length]);

  if (!open) return null;
  const empty = reminders.length === 0 && schedules.length === 0 && timers.length === 0;
  return (
    <div className="fixed inset-0 z-50" aria-hidden={false}>
      <button aria-label="Close scheduled" onClick={onClose} className="absolute inset-0 h-full w-full bg-black/55" />
      <div ref={panelRef} role="dialog" aria-modal="true" aria-labelledby="scheduled-title" className="absolute inset-y-0 right-0 flex w-full flex-col border-l border-line bg-sidebar shadow-2xl sm:w-[420px]">
        <header className="flex items-center justify-between border-b border-line px-5 py-4">
          <div><h2 id="scheduled-title" className="text-base font-medium text-zinc-100">Scheduled</h2><p className="mt-0.5 text-xs text-zinc-500">Reminders, recurring tasks, and timers</p></div>
          <button onClick={onClose} aria-label="Close scheduled" className="min-h-11 min-w-11 rounded-lg text-zinc-400 hover:bg-zinc-800 hover:text-white">✕</button>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          {empty && <p className="surface-card p-5 text-center text-sm text-zinc-500">Nothing scheduled. Ask Jarvis to remind you, set a timer, or schedule a recurring task.</p>}

          {timers.length > 0 && (
            <section className="mb-5" aria-labelledby="timers-head">
              <h3 id="timers-head" className="px-1 text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">Timers</h3>
              <div className="mt-2 space-y-2">
                {timers.map((timer) => (
                  <div key={timer.id} className="surface-card flex items-center justify-between px-3 py-2.5">
                    <span className="min-w-0 truncate text-sm text-zinc-200">{timer.label || "Timer"}</span>
                    <span className="ml-3 shrink-0 font-hudmono tabular-nums text-sm text-zinc-300">{countdown(timer.ends_at)}</span>
                  </div>
                ))}
              </div>
            </section>
          )}

          {reminders.length > 0 && (
            <section className="mb-5" aria-labelledby="reminders-head">
              <h3 id="reminders-head" className="px-1 text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">Reminders</h3>
              <div className="mt-2 space-y-2">
                {reminders.map((reminder) => (
                  <div key={reminder.id} className="surface-card px-3 py-2.5">
                    <div className="flex items-start justify-between gap-3">
                      <p className="min-w-0 flex-1 text-sm text-zinc-200">{reminder.message}</p>
                      <button type="button" onClick={() => onCancelReminder(reminder.id)} className="shrink-0 rounded-lg px-2 py-1 text-xs text-zinc-500 hover:bg-zinc-800 hover:text-red-300">Cancel</button>
                    </div>
                    <p className="mt-1 font-hudmono text-[10px] text-zinc-500">{reminder.condition ? `when ${reminder.condition}` : formatAt(reminder.fire_at)}</p>
                  </div>
                ))}
              </div>
            </section>
          )}

          {schedules.length > 0 && (
            <section aria-labelledby="recurring-head">
              <h3 id="recurring-head" className="px-1 text-[10px] font-medium uppercase tracking-[0.14em] text-zinc-500">Recurring</h3>
              <div className="mt-2 space-y-2">
                {schedules.map((task) => (
                  <div key={task.id} className="surface-card px-3 py-2.5">
                    <p className="text-sm text-zinc-200">{task.prompt}</p>
                    <p className="mt-1 font-hudmono text-[10px] text-zinc-500">{task.schedule}{task.enabled ? ` · next ${formatAt(task.next_run_at)}` : " · paused"}</p>
                    <div className="mt-2 flex gap-2">
                      <button type="button" onClick={() => onToggleSchedule(task.id, !task.enabled)} className="rounded-lg border border-line px-2.5 py-1 text-xs text-zinc-300 hover:bg-zinc-800">{task.enabled ? "Pause" : "Resume"}</button>
                      <button type="button" onClick={() => onDeleteSchedule(task.id)} className="rounded-lg px-2.5 py-1 text-xs text-zinc-500 hover:bg-zinc-800 hover:text-red-300">Delete</button>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
