export type ComposerKey = {
  key: string;
  shiftKey: boolean;
  isComposing: boolean;
};

export function shouldSubmitComposer(key: ComposerKey): boolean {
  return key.key === "Enter" && !key.shiftKey && !key.isComposing;
}

export function firstImage<T extends { type: string }>(files: Iterable<T>): T | undefined {
  return [...files].find((file) => file.type.startsWith("image/"));
}
