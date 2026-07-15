// Milestone AW — slash-command logic for the HUD chat input. Pure logic
// (vitest-tested like speakQueue); page.tsx owns the popup rendering, key
// handling, and built-in dispatch.

export type SlashCommand = {
  name: string; // what completes into the input: "help", "file-rent"
  description: string;
  kind: "builtin" | "skill";
};

export const BUILTIN_COMMANDS: SlashCommand[] = [
  { name: "help", description: "List available commands", kind: "builtin" },
  {
    name: "clear",
    description: "Clear the on-screen transcript (history is kept — reload restores it)",
    kind: "builtin",
  },
  { name: "settings", description: "Open Settings", kind: "builtin" },
];

// "/he" → "he"; null when the input isn't a slash command in progress: the
// slash must be the very first character, and once a space appears the
// command is committed (args underway) so the menu stops suggesting.
export function slashQuery(input: string): string | null {
  if (!input.startsWith("/")) return null;
  const rest = input.slice(1);
  if (rest.includes(" ")) return null;
  return rest;
}

// Built-ins first, then skills, deduped by name — built-ins win collisions.
export function mergeCommands(skills: { name: string; description: string }[]): SlashCommand[] {
  const taken = new Set(BUILTIN_COMMANDS.map((c) => c.name));
  const out = [...BUILTIN_COMMANDS];
  for (const s of skills) {
    if (taken.has(s.name)) continue;
    taken.add(s.name);
    out.push({ name: s.name, description: s.description, kind: "skill" });
  }
  return out;
}

export function filterCommands(commands: SlashCommand[], query: string): SlashCommand[] {
  const q = query.toLowerCase();
  return commands.filter((c) => c.name.startsWith(q));
}

// Trailing space so a skill invocation flows straight into its arguments;
// for built-ins handleSubmit trims it away.
export function completeCommand(name: string): string {
  return `/${name} `;
}

// The bare built-in name a submitted text triggers, or null. Exact match
// only — "/clear the couch" is a message, not a command.
export function matchBuiltin(text: string): SlashCommand["name"] | null {
  const t = text.trim();
  if (!t.startsWith("/")) return null;
  const name = t.slice(1).toLowerCase();
  return BUILTIN_COMMANDS.some((c) => c.name === name) ? name : null;
}

export function helpText(commands: SlashCommand[]): string {
  return [
    "Slash commands:",
    ...commands.map((c) => `/${c.name} — ${c.description}`),
  ].join("\n");
}
