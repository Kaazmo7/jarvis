import type { ActivityItem, ActivityResponse, RunningTask } from "./api";

export function addActivityItem(state: ActivityResponse, item: ActivityItem): ActivityResponse {
  if (state.items.some((existing) => existing.id === item.id)) return state;
  return {
    ...state,
    items: [item, ...state.items].slice(0, 200),
    unread_count: state.unread_count + (item.read_at ? 0 : 1),
  };
}

export function addRunningTask(state: ActivityResponse, task: RunningTask): ActivityResponse {
  if (state.running_tasks.some((existing) => existing.id === task.id)) return state;
  return { ...state, running_tasks: [...state.running_tasks, task] };
}

export function formatElapsed(startedAt: string, now = Date.now()): string {
  const normalized = startedAt.includes("T") ? startedAt : `${startedAt.replace(" ", "T")}Z`;
  const seconds = Math.max(0, Math.floor((now - Date.parse(normalized)) / 1000));
  const minutes = Math.floor(seconds / 60);
  const hours = Math.floor(minutes / 60);
  if (hours) return `${hours}h ${minutes % 60}m`;
  if (minutes) return `${minutes}m ${seconds % 60}s`;
  return `${seconds}s`;
}
