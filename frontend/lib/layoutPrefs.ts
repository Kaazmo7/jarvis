// Milestone BL — persisted workspace-layout preferences (sidebar width and
// collapse, dock side and size). Pure helpers so the clamping rules are
// unit-testable; localStorage access degrades to the fallback during SSR.

export function clampSize(raw: unknown, min: number, max: number, fallback: number): number {
  // parseFloat semantics: null/undefined/"" are missing (fallback), not 0.
  const value = typeof raw === "number" ? raw : parseFloat(String(raw));
  if (!Number.isFinite(value)) return fallback;
  return Math.max(min, Math.min(max, value));
}

export function loadSize(key: string, min: number, max: number, fallback: number): number {
  if (typeof localStorage === "undefined") return fallback;
  const raw = localStorage.getItem(key);
  if (raw === null) return fallback;
  return clampSize(raw, min, max, fallback);
}

export function saveSize(key: string, value: number): void {
  if (typeof localStorage === "undefined") return;
  localStorage.setItem(key, String(Math.round(value)));
}

export function loadFlag(key: string): boolean {
  if (typeof localStorage === "undefined") return false;
  return localStorage.getItem(key) === "1";
}

export function saveFlag(key: string, value: boolean): void {
  if (typeof localStorage === "undefined") return;
  if (value) localStorage.setItem(key, "1");
  else localStorage.removeItem(key);
}

export type DockPosition = "right" | "bottom";

export function loadDockPosition(key: string): DockPosition {
  if (typeof localStorage === "undefined") return "right";
  return localStorage.getItem(key) === "bottom" ? "bottom" : "right";
}
