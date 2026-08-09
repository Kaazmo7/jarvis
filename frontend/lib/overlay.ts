// Focus-trap logic shared by every Overlay surface (drawers, dialogs, the
// mobile sidebar). Pure so it can be vitest-tested without a DOM — the
// component passes in the focusable list and the active element.

export const FOCUSABLE_SELECTOR =
  'button, summary, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])';

// Which element should receive focus when Tab (or Shift+Tab) is pressed
// inside a trapped panel. Returns null when the browser's natural move is
// already correct (focus is mid-panel). Focus that escaped the panel (or
// never entered it) is pulled back to the boundary element.
export function trapTabTarget<T>(
  focusables: readonly T[],
  active: unknown,
  shiftKey: boolean
): T | null {
  if (focusables.length === 0) return null;
  const first = focusables[0];
  const last = focusables[focusables.length - 1];
  if (!focusables.includes(active as T)) return shiftKey ? last : first;
  if (!shiftKey && active === last) return first;
  if (shiftKey && active === first) return last;
  return null;
}
