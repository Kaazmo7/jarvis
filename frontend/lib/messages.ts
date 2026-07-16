// Milestone BG — pure helpers for message-level controls.

// Matches the backend's storage marker for a reply the user stopped mid-stream
// (main.py's interrupted save and the voice barge-in path use the same suffix).
const INTERRUPTED_SUFFIX = " [interrupted]";

// Matches agent.py's _IMAGE_MARKER — appended to the saved text of a user turn
// that carried an image. The image bytes aren't stored, so retry/edit on such a
// turn can't reproduce the original context; the UI hides those controls.
const IMAGE_MARKER = "\n[image attached]";

export function parseInterrupted(content: string): { text: string; interrupted: boolean } {
  if (content.endsWith(INTERRUPTED_SUFFIX)) {
    return { text: content.slice(0, -INTERRUPTED_SUFFIX.length), interrupted: true };
  }
  return { text: content, interrupted: false };
}

export function hasImageMarker(content: string): boolean {
  return content.endsWith(IMAGE_MARKER);
}

export type Annotatable = {
  role: string;
  text: string;
  id?: number;
  siblings?: number[];
  interrupted?: boolean;
};

/**
 * Annotate the on-screen transcript with server ids/siblings after a turn
 * settles, pairing local and server messages from the tail (the visible tail
 * mirrors the active path's tail). Never removes or reorders local messages,
 * so client-only bubbles (tool badges, error explainers, proactive pushes)
 * survive; a local message with no server match is simply skipped. A server
 * text is also matched with its image marker stripped — optimistic image sends
 * render without the stored suffix.
 */
export function annotateFromServer<M extends Annotatable>(local: M[], server: Annotatable[]): M[] {
  const merged = [...local];
  let j = server.length - 1;
  for (let i = merged.length - 1; i >= 0 && j >= 0; i--) {
    const s = server[j];
    const matches =
      merged[i].role === s.role &&
      (s.text === merged[i].text ||
        (hasImageMarker(s.text) && s.text.slice(0, -IMAGE_MARKER.length) === merged[i].text));
    if (matches) {
      merged[i] = {
        ...merged[i],
        id: s.id,
        siblings: s.siblings,
        interrupted: s.interrupted || merged[i].interrupted,
      };
      j--;
    }
  }
  return merged;
}

export type SiblingNav = { index: number; count: number; prev: number | null; next: number | null };

// Branch controls for one message: its position among the messages sharing its
// parent, and the sibling ids one step either way. Null when there's no fork
// here (or the message isn't server-synced yet, so ids are unknown).
export function siblingNav(siblings: number[] | undefined, id: number | undefined): SiblingNav | null {
  if (id === undefined || !siblings || siblings.length < 2) return null;
  const index = siblings.indexOf(id);
  if (index === -1) return null;
  return {
    index,
    count: siblings.length,
    prev: index > 0 ? siblings[index - 1] : null,
    next: index < siblings.length - 1 ? siblings[index + 1] : null,
  };
}
