import { describe, expect, it } from "vitest";
import {
  BUILTIN_COMMANDS,
  completeCommand,
  filterCommands,
  helpText,
  matchBuiltin,
  mergeCommands,
  slashQuery,
} from "./slashCommands";

describe("slashQuery", () => {
  it("triggers only on a leading slash", () => {
    expect(slashQuery("/")).toBe("");
    expect(slashQuery("/he")).toBe("he");
    expect(slashQuery("hello")).toBeNull();
    expect(slashQuery("see /etc for details")).toBeNull();
    expect(slashQuery("")).toBeNull();
  });

  it("stops suggesting once args begin", () => {
    expect(slashQuery("/help ")).toBeNull();
    expect(slashQuery("/file-rent for June")).toBeNull();
  });
});

describe("mergeCommands", () => {
  it("puts built-ins first and appends skills", () => {
    const merged = mergeCommands([{ name: "file-rent", description: "Rent steps" }]);
    expect(merged.slice(0, BUILTIN_COMMANDS.length)).toEqual(BUILTIN_COMMANDS);
    expect(merged.at(-1)).toEqual({ name: "file-rent", description: "Rent steps", kind: "skill" });
  });

  it("built-ins win name collisions", () => {
    const merged = mergeCommands([{ name: "help", description: "impostor" }]);
    expect(merged.filter((c) => c.name === "help")).toEqual([BUILTIN_COMMANDS[0]]);
  });
});

describe("filterCommands", () => {
  const cmds = mergeCommands([{ name: "file-rent", description: "" }]);

  it("prefix-filters case-insensitively", () => {
    expect(filterCommands(cmds, "HE").map((c) => c.name)).toEqual(["help"]);
    expect(filterCommands(cmds, "file").map((c) => c.name)).toEqual(["file-rent"]);
  });

  it("empty query returns everything", () => {
    expect(filterCommands(cmds, "").length).toBe(cmds.length);
  });

  it("no match returns empty", () => {
    expect(filterCommands(cmds, "zzz")).toEqual([]);
  });
});

describe("completeCommand", () => {
  it("adds the slash and a trailing space for args", () => {
    expect(completeCommand("file-rent")).toBe("/file-rent ");
  });
});

describe("matchBuiltin", () => {
  it("matches the bare command, trimmed, any case", () => {
    expect(matchBuiltin("/clear")).toBe("clear");
    expect(matchBuiltin("/HELP ")).toBe("help");
    expect(matchBuiltin("/settings")).toBe("settings");
  });

  it("does not match commands with args or unknown names", () => {
    expect(matchBuiltin("/clear the couch")).toBeNull();
    expect(matchBuiltin("/file-rent")).toBeNull();
    expect(matchBuiltin("clear")).toBeNull();
  });
});

describe("helpText", () => {
  it("lists every command on its own line", () => {
    const text = helpText(mergeCommands([{ name: "file-rent", description: "Rent steps" }]));
    expect(text).toContain("/help — List available commands");
    expect(text).toContain("/file-rent — Rent steps");
  });
});
