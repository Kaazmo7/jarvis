import { describe, expect, it } from "vitest";
import { computeLayout, hitZone, type LayoutInput } from "./panelLayout";

const base: LayoutInput = {
  container: { width: 1200, height: 800 },
  panels: {
    terminal: { open: false, zone: "right" },
    browser: { open: false, zone: "right" },
  },
  rightWidth: 500,
  bottomHeight: 300,
  rightSplit: 0.5,
  bottomSplit: 0.5,
};

function input(overrides: Partial<LayoutInput> & { panels?: LayoutInput["panels"] }): LayoutInput {
  return { ...base, ...overrides, panels: overrides.panels ?? base.panels };
}

describe("computeLayout", () => {
  it("reserves no space with everything closed", () => {
    const layout = computeLayout(base);
    expect(layout.mainPad).toEqual({ right: 0, bottom: 0 });
    expect(layout.rightZone).toBeNull();
    expect(layout.bottomZone).toBeNull();
    expect(layout.rects).toEqual({});
  });

  it("gives a lone right panel the full zone height", () => {
    const layout = computeLayout(input({
      panels: { terminal: { open: true, zone: "right" }, browser: { open: false, zone: "right" } },
    }));
    expect(layout.rects.terminal).toEqual({ left: 700, top: 0, width: 500, height: 800 });
    expect(layout.mainPad).toEqual({ right: 500, bottom: 0 });
  });

  it("stacks two right panels vertically by the split", () => {
    const layout = computeLayout(input({
      rightSplit: 0.25,
      panels: { terminal: { open: true, zone: "right" }, browser: { open: true, zone: "right" } },
    }));
    expect(layout.rects.terminal).toEqual({ left: 700, top: 0, width: 500, height: 200 });
    expect(layout.rects.browser).toEqual({ left: 700, top: 200, width: 500, height: 600 });
  });

  it("puts the bottom zone left of the right zone", () => {
    const layout = computeLayout(input({
      panels: { terminal: { open: true, zone: "bottom" }, browser: { open: true, zone: "right" } },
    }));
    expect(layout.rects.browser).toEqual({ left: 700, top: 0, width: 500, height: 800 });
    expect(layout.rects.terminal).toEqual({ left: 0, top: 500, width: 700, height: 300 });
    expect(layout.mainPad).toEqual({ right: 500, bottom: 300 });
  });

  it("splits a shared bottom zone side by side and clamps the split", () => {
    const layout = computeLayout(input({
      bottomSplit: 0.05, // clamps to 0.2
      panels: { terminal: { open: true, zone: "bottom" }, browser: { open: true, zone: "bottom" } },
    }));
    expect(layout.rects.terminal).toEqual({ left: 0, top: 500, width: 240, height: 300 });
    expect(layout.rects.browser).toEqual({ left: 240, top: 500, width: 960, height: 300 });
  });

  it("clamps zone sizes to the container", () => {
    const layout = computeLayout(input({
      rightWidth: 5000,
      bottomHeight: 5000,
      panels: { terminal: { open: true, zone: "right" }, browser: { open: true, zone: "bottom" } },
    }));
    expect(layout.mainPad.right).toBe(1200 * 0.85);
    expect(layout.mainPad.bottom).toBe(800 * 0.75);
  });
});

describe("hitZone", () => {
  const container = { width: 1200, height: 800 };
  it("maps edge bands to zones and the middle to null", () => {
    expect(hitZone(1100, 400, container)).toBe("right");
    expect(hitZone(600, 700, container)).toBe("bottom");
    expect(hitZone(600, 400, container)).toBeNull();
  });
  it("right band wins the corner and outside is null", () => {
    expect(hitZone(1150, 780, container)).toBe("right");
    expect(hitZone(-5, 400, container)).toBeNull();
    expect(hitZone(600, 900, container)).toBeNull();
  });
});
