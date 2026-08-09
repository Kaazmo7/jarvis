import { describe, expect, it } from "vitest";

import { Annotatable, annotateFromServer, hasImageMarker, parseInterrupted, siblingNav } from "./messages";

describe("parseInterrupted", () => {
  it("strips the marker and flags the message", () => {
    expect(parseInterrupted("Partial reply [interrupted]")).toEqual({
      text: "Partial reply",
      interrupted: true,
    });
  });

  it("leaves normal replies untouched", () => {
    expect(parseInterrupted("Full reply.")).toEqual({ text: "Full reply.", interrupted: false });
  });

  it("only matches the trailing marker", () => {
    const mid = "A [interrupted] mention mid-text";
    expect(parseInterrupted(mid)).toEqual({ text: mid, interrupted: false });
  });
});

describe("hasImageMarker", () => {
  it("detects an image-attached turn", () => {
    expect(hasImageMarker("What's in this?\n[image attached]")).toBe(true);
  });

  it("ignores plain text", () => {
    expect(hasImageMarker("What's in this?")).toBe(false);
  });
});

describe("annotateFromServer", () => {
  it("pairs from the tail and copies id/siblings", () => {
    const local: (Annotatable & { tools?: string[] })[] = [
      { role: "user", text: "q" },
      { role: "jarvis", text: "a", tools: ["web_search"] },
    ];
    const server = [
      { role: "user", text: "q", id: 1, siblings: [1] },
      { role: "jarvis", text: "a", id: 2, siblings: [2, 5] },
    ];
    const merged = annotateFromServer(local, server);
    expect(merged[0]).toMatchObject({ id: 1, siblings: [1] });
    expect(merged[1]).toMatchObject({ id: 2, siblings: [2, 5], tools: ["web_search"] });
  });

  it("skips local-only bubbles without derailing older pairs", () => {
    const local: Annotatable[] = [
      { role: "user", text: "q" },
      { role: "jarvis", text: "Jarvis hit an error: nope" }, // never persisted
    ];
    const server = [{ role: "user", text: "q", id: 1, siblings: [1] }];
    const merged = annotateFromServer(local, server);
    expect(merged[0].id).toBe(1);
    expect(merged[1].id).toBeUndefined();
  });

  it("matches an optimistic image send against the stored marker text", () => {
    const local: Annotatable[] = [{ role: "user", text: "what is this?" }];
    const server = [
      { role: "user", text: "what is this?\n[image attached]", id: 3, siblings: [3] },
    ];
    expect(annotateFromServer(local, server)[0].id).toBe(3);
  });

  it("carries the server's interrupted flag without clearing a local one", () => {
    const local = [{ role: "jarvis", text: "partial", interrupted: true }];
    const server = [{ role: "jarvis", text: "partial", id: 4, siblings: [4] }];
    expect(annotateFromServer(local, server)[0].interrupted).toBe(true);
  });

  it("never removes local messages", () => {
    const local = [{ role: "jarvis", text: "reminder ping" }];
    expect(annotateFromServer(local, [])).toHaveLength(1);
  });
});

describe("siblingNav", () => {
  it("returns null when there is no fork", () => {
    expect(siblingNav([5], 5)).toBeNull();
    expect(siblingNav(undefined, 5)).toBeNull();
    expect(siblingNav([5, 9], undefined)).toBeNull();
  });

  it("returns null when the id is not among the siblings", () => {
    expect(siblingNav([5, 9], 7)).toBeNull();
  });

  it("positions the message and exposes prev/next ids", () => {
    expect(siblingNav([5, 9, 12], 9)).toEqual({ index: 1, count: 3, prev: 5, next: 12 });
    expect(siblingNav([5, 9, 12], 5)).toEqual({ index: 0, count: 3, prev: null, next: 9 });
    expect(siblingNav([5, 9, 12], 12)).toEqual({ index: 2, count: 3, prev: 9, next: null });
  });
});
