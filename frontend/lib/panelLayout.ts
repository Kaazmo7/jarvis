// Milestone BM — the workspace panel layout engine. Terminal and browser are
// independent panels, each docked to the right or bottom edge of the
// workspace area; a zone with both panels splits it (right zone: stacked
// vertically, bottom zone: side by side). Pure geometry so it's unit-testable;
// the component turns these rects into absolutely-positioned boxes, which is
// what lets a panel change zones without changing its place in the React
// tree (the terminal's PTY must never remount).

export type PanelId = "terminal" | "browser";
export type Zone = "right" | "bottom";
export type PanelState = { open: boolean; zone: Zone };
export type Rect = { left: number; top: number; width: number; height: number };

// Stable render/order identity: terminal always precedes browser in a zone.
export const PANEL_ORDER: readonly PanelId[] = ["terminal", "browser"];

export const MIN_RIGHT_WIDTH = 320;
export const MIN_BOTTOM_HEIGHT = 180;
export const SPLIT_MIN = 0.2; // neither side of a shared zone may vanish

export type LayoutInput = {
  container: { width: number; height: number };
  panels: Record<PanelId, PanelState>;
  rightWidth: number;
  bottomHeight: number;
  // First panel's (terminal's) share of a shared zone, 0..1.
  rightSplit: number;
  bottomSplit: number;
};

export type Layout = {
  rects: Partial<Record<PanelId, Rect>>;
  // Reserved space the chat column must leave free.
  mainPad: { right: number; bottom: number };
  rightZone: Rect | null;
  bottomZone: Rect | null;
};

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

export function computeLayout({ container, panels, rightWidth, bottomHeight, rightSplit, bottomSplit }: LayoutInput): Layout {
  const rightPanels = PANEL_ORDER.filter((id) => panels[id].open && panels[id].zone === "right");
  const bottomPanels = PANEL_ORDER.filter((id) => panels[id].open && panels[id].zone === "bottom");

  // Zone sizes clamped so the chat column stays usable at any window size.
  const width = rightPanels.length
    ? clamp(rightWidth, MIN_RIGHT_WIDTH, Math.max(MIN_RIGHT_WIDTH, container.width * 0.85))
    : 0;
  const height = bottomPanels.length
    ? clamp(bottomHeight, MIN_BOTTOM_HEIGHT, Math.max(MIN_BOTTOM_HEIGHT, container.height * 0.75))
    : 0;

  const rightZone: Rect | null = rightPanels.length
    ? { left: container.width - width, top: 0, width, height: container.height }
    : null;
  // The bottom zone sits left of the right zone (VS Code's default), so the
  // right zone keeps full height.
  const bottomZone: Rect | null = bottomPanels.length
    ? { left: 0, top: container.height - height, width: container.width - width, height }
    : null;

  const rects: Partial<Record<PanelId, Rect>> = {};
  if (rightZone) {
    const share = rightPanels.length === 2 ? clamp(rightSplit, SPLIT_MIN, 1 - SPLIT_MIN) : 1;
    const firstHeight = Math.round(rightZone.height * share);
    rightPanels.forEach((id, index) => {
      rects[id] = index === 0
        ? { ...rightZone, height: rightPanels.length === 2 ? firstHeight : rightZone.height }
        : { ...rightZone, top: firstHeight, height: rightZone.height - firstHeight };
    });
  }
  if (bottomZone) {
    const share = bottomPanels.length === 2 ? clamp(bottomSplit, SPLIT_MIN, 1 - SPLIT_MIN) : 1;
    const firstWidth = Math.round(bottomZone.width * share);
    bottomPanels.forEach((id, index) => {
      rects[id] = index === 0
        ? { ...bottomZone, width: bottomPanels.length === 2 ? firstWidth : bottomZone.width }
        : { ...bottomZone, left: firstWidth, width: bottomZone.width - firstWidth };
    });
  }

  return { rects, mainPad: { right: width, bottom: height }, rightZone, bottomZone };
}

// Which zone a dragged panel header is pointing at. Generous edge bands so
// the drop target is easy to hit; null means "keep current zone".
export function hitZone(x: number, y: number, container: { width: number; height: number }): Zone | null {
  if (x < 0 || y < 0 || x > container.width || y > container.height) return null;
  const rightBand = Math.max(220, container.width * 0.28);
  const bottomBand = Math.max(180, container.height * 0.32);
  if (x > container.width - rightBand) return "right";
  if (y > container.height - bottomBand) return "bottom";
  return null;
}
