import { describe, expect, it } from "vitest";
import { trapTabTarget } from "./overlay";

const a = { name: "a" };
const b = { name: "b" };
const c = { name: "c" };

describe("trapTabTarget", () => {
  it("wraps forward from the last element to the first", () => {
    expect(trapTabTarget([a, b, c], c, false)).toBe(a);
  });

  it("wraps backward from the first element to the last", () => {
    expect(trapTabTarget([a, b, c], a, true)).toBe(c);
  });

  it("lets the browser handle mid-panel moves", () => {
    expect(trapTabTarget([a, b, c], b, false)).toBeNull();
    expect(trapTabTarget([a, b, c], b, true)).toBeNull();
  });

  it("lets the browser move off non-boundary edges", () => {
    expect(trapTabTarget([a, b, c], a, false)).toBeNull();
    expect(trapTabTarget([a, b, c], c, true)).toBeNull();
  });

  it("pulls escaped focus back to the boundary", () => {
    const outside = { name: "outside" };
    expect(trapTabTarget([a, b, c], outside, false)).toBe(a);
    expect(trapTabTarget([a, b, c], outside, true)).toBe(c);
    expect(trapTabTarget([a, b, c], null, false)).toBe(a);
  });

  it("keeps a single element trapped in both directions", () => {
    expect(trapTabTarget([a], a, false)).toBe(a);
    expect(trapTabTarget([a], a, true)).toBe(a);
  });

  it("returns null when nothing is focusable", () => {
    expect(trapTabTarget([], a, false)).toBeNull();
  });
});
