import { beforeEach, describe, expect, it } from "vitest";
import { clampSize, loadDockPosition, loadFlag, loadSize, saveFlag, saveSize } from "./layoutPrefs";

// The vitest environment is plain node (pure-logic suite) — provide the
// minimal Storage surface the lib touches.
const store = new Map<string, string>();
(globalThis as { localStorage?: unknown }).localStorage = {
  getItem: (k: string) => store.get(k) ?? null,
  setItem: (k: string, v: string) => void store.set(k, String(v)),
  removeItem: (k: string) => void store.delete(k),
  clear: () => store.clear(),
};

beforeEach(() => localStorage.clear());

describe("clampSize", () => {
  it("clamps into [min, max]", () => {
    expect(clampSize(100, 190, 400, 240)).toBe(190);
    expect(clampSize(1000, 190, 400, 240)).toBe(400);
    expect(clampSize(300, 190, 400, 240)).toBe(300);
  });

  it("falls back on garbage", () => {
    expect(clampSize("nope", 190, 400, 240)).toBe(240);
    expect(clampSize(null, 190, 400, 240)).toBe(240);
    expect(clampSize(NaN, 190, 400, 240)).toBe(240);
  });
});

describe("persistence round-trips", () => {
  it("size survives save/load and clamps stored junk", () => {
    saveSize("w", 267.6);
    expect(loadSize("w", 190, 400, 240)).toBe(268);
    localStorage.setItem("w", "junk");
    expect(loadSize("w", 190, 400, 240)).toBe(240);
    expect(loadSize("missing", 190, 400, 240)).toBe(240);
  });

  it("flag defaults false, saves true, and clears", () => {
    expect(loadFlag("c")).toBe(false);
    saveFlag("c", true);
    expect(loadFlag("c")).toBe(true);
    saveFlag("c", false);
    expect(localStorage.getItem("c")).toBeNull();
  });

  it("dock position accepts only 'bottom', else right", () => {
    expect(loadDockPosition("d")).toBe("right");
    localStorage.setItem("d", "bottom");
    expect(loadDockPosition("d")).toBe("bottom");
    localStorage.setItem("d", "weird");
    expect(loadDockPosition("d")).toBe("right");
  });
});
