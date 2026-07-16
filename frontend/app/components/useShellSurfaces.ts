"use client";

import { useCallback, useEffect, useState } from "react";
import {
  cancelReminder,
  deleteSchedule,
  deleteSession,
  dismissActivity,
  getActivity,
  getScheduled,
  getSessions,
  readAllActivity,
  renameSession,
  searchSessions,
  updateSchedule,
  type ActivityResponse,
  type ScheduledResponse,
  type SessionInfo,
} from "@/lib/api";
import { useToast } from "@/app/components/ToastProvider";

// Milestone BD — the sidebar's status surfaces (Recent sessions, Activity,
// Scheduled) and their drawers, extracted verbatim from the chat page so
// Settings can render the same shell. The chat page still owns everything
// live (device socket, timers, queue) and feeds events through the returned
// setters/refreshers.
export function useShellSurfaces(token: string | null, onSessionDeleted?: (id: string) => void) {
  const { toast } = useToast();
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [activityOpen, setActivityOpen] = useState(false);
  const [activityState, setActivityState] = useState<ActivityResponse>({ items: [], running_tasks: [], unread_count: 0 });
  const [scheduledOpen, setScheduledOpen] = useState(false);
  const [scheduledState, setScheduledState] = useState<ScheduledResponse>({ reminders: [], schedules: [], timers: [] });

  const refreshActivity = useCallback(async () => {
    if (!token) return;
    try { setActivityState(await getActivity(token)); }
    catch { toast("Failed to refresh activity", "error"); }
  }, [token, toast]);

  const closeActivity = useCallback(() => setActivityOpen(false), []);
  const openActivity = useCallback(async () => {
    setActivityOpen(true);
    if (!token) return;
    try {
      const latest = await getActivity(token);
      setActivityState(latest);
      await readAllActivity(token);
      setActivityState((state) => ({
        ...state, unread_count: 0,
        items: state.items.map((item) => ({ ...item, read_at: item.read_at ?? new Date().toISOString() })),
      }));
    } catch { toast("Failed to open activity", "error"); }
  }, [token, toast]);

  const handleDismissActivity = useCallback(async (id: number) => {
    if (!token) return;
    try {
      await dismissActivity(id, token);
      setActivityState((state) => ({ ...state, items: state.items.filter((item) => item.id !== id) }));
    } catch { toast("Failed to dismiss activity", "error"); }
  }, [token, toast]);

  const refreshScheduled = useCallback(async () => {
    if (!token) return;
    try { setScheduledState(await getScheduled(token)); }
    catch { toast("Failed to refresh scheduled", "error"); }
  }, [token, toast]);

  // Milestone BA — the sidebar Recent list. Refreshed after each completed
  // turn (a first exchange may have just auto-titled the session) — silent on
  // failure, it's a nicety not a signal.
  const refreshSessions = useCallback(async () => {
    if (!token) return;
    try { setSessions(await getSessions(token)); }
    catch { /* list keeps its last state */ }
  }, [token]);

  // Milestone BE — conversation management. Rename is optimistic (revert via
  // refresh on failure); delete removes the row immediately but defers the
  // server DELETE past the undo toast's 6s window — Undo just cancels it.
  const handleRenameSession = useCallback(async (id: string, title: string) => {
    const trimmed = title.trim();
    if (!token || !trimmed) return;
    setSessions((current) => current.map((s) => (s.id === id ? { ...s, title: trimmed } : s)));
    try { await renameSession(id, trimmed, token); }
    catch { toast("Failed to rename conversation", "error"); void refreshSessions(); }
  }, [token, toast, refreshSessions]);

  const handleDeleteSession = useCallback((id: string) => {
    if (!token) return;
    setSessions((current) => current.filter((s) => s.id !== id));
    onSessionDeleted?.(id);
    const timeout = window.setTimeout(() => {
      deleteSession(id, token).catch(() => {
        toast("Failed to delete conversation", "error");
        void refreshSessions();
      });
    }, 6500);
    toast("Conversation deleted", "info", {
      label: "Undo",
      onClick: () => { window.clearTimeout(timeout); void refreshSessions(); },
    });
  }, [token, toast, refreshSessions, onSessionDeleted]);

  const handleSearchSessions = useCallback(async (query: string): Promise<SessionInfo[]> => {
    if (!token) return [];
    return searchSessions(query, token);
  }, [token]);

  const closeScheduled = useCallback(() => setScheduledOpen(false), []);
  const openScheduled = useCallback(async () => {
    setScheduledOpen(true);
    await refreshScheduled();
  }, [refreshScheduled]);

  const handleCancelReminder = useCallback(async (id: number) => {
    if (!token) return;
    try {
      await cancelReminder(id, token);
      setScheduledState((state) => ({ ...state, reminders: state.reminders.filter((r) => r.id !== id) }));
      toast("Reminder cancelled", "success");
    } catch { toast("Failed to cancel reminder", "error"); }
  }, [token, toast]);

  const handleToggleSchedule = useCallback(async (id: number, enabled: boolean) => {
    if (!token) return;
    try {
      await updateSchedule(id, enabled, token);
      setScheduledState((state) => ({ ...state, schedules: state.schedules.map((s) => s.id === id ? { ...s, enabled } : s) }));
    } catch { toast("Failed to update schedule", "error"); }
  }, [token, toast]);

  const handleDeleteSchedule = useCallback(async (id: number) => {
    if (!token) return;
    try {
      await deleteSchedule(id, token);
      setScheduledState((state) => ({ ...state, schedules: state.schedules.filter((s) => s.id !== id) }));
      toast("Recurring task deleted", "success");
    } catch { toast("Failed to delete schedule", "error"); }
  }, [token, toast]);

  const enableNotifications = useCallback(async () => {
    if (typeof Notification === "undefined") { toast("Desktop notifications are not supported here", "error"); return; }
    try {
      const permission = await Notification.requestPermission();
      toast(permission === "granted" ? "Desktop notifications enabled" : "Desktop notifications were not enabled", permission === "granted" ? "success" : "info");
    } catch { toast("Could not enable desktop notifications", "error"); }
  }, [toast]);

  useEffect(() => {
    if (!token) return;
    getActivity(token).then(setActivityState).catch(() => toast("Failed to refresh activity", "error"));
    getScheduled(token).then(setScheduledState).catch(() => {});
    void refreshSessions();
  }, [token, toast, refreshSessions]);

  return {
    sessions,
    refreshSessions,
    handleRenameSession,
    handleDeleteSession,
    handleSearchSessions,
    activityOpen,
    activityState,
    setActivityState,
    openActivity,
    closeActivity,
    refreshActivity,
    handleDismissActivity,
    scheduledOpen,
    scheduledState,
    openScheduled,
    closeScheduled,
    refreshScheduled,
    handleCancelReminder,
    handleToggleSchedule,
    handleDeleteSchedule,
    enableNotifications,
  };
}
