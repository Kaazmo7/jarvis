import { describe, expect, it } from "vitest";
import { firstImage, shouldSubmitComposer } from "./composer";

describe("shouldSubmitComposer", () => {
  it("submits plain Enter", () => {
    expect(shouldSubmitComposer({ key: "Enter", shiftKey: false, isComposing: false })).toBe(true);
  });

  it("keeps Shift+Enter as a newline and respects IME composition", () => {
    expect(shouldSubmitComposer({ key: "Enter", shiftKey: true, isComposing: false })).toBe(false);
    expect(shouldSubmitComposer({ key: "Enter", shiftKey: false, isComposing: true })).toBe(false);
    expect(shouldSubmitComposer({ key: "Tab", shiftKey: false, isComposing: false })).toBe(false);
  });
});

describe("firstImage", () => {
  it("selects the first image and ignores other attachment types", () => {
    const files = [
      { name: "notes.txt", type: "text/plain" },
      { name: "first.png", type: "image/png" },
      { name: "second.jpg", type: "image/jpeg" },
    ];
    expect(firstImage(files)?.name).toBe("first.png");
    expect(firstImage([{ name: "notes.txt", type: "text/plain" }])).toBeUndefined();
  });
});
