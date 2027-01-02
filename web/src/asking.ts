/** Where a message goes, in words. */
import type { Asked } from "./api";

/** Say where each choice led, and how it was made. */
export function wordsFor(asked: Asked[]): { went: string; to: string | null; said: string }[] {
  return asked.map(({ name, how, why }, index) => {
    const reason = why && `It said: “${why}”`;
    return {
      went: name === null ? "Nobody answers" : index ? "Then to" : "Went to", to: name,
      said: how === "rule" ? why : how === "only one" ? "The only one here"
        : how === "nothing fits" ? [name === null ? "Nothing fits." : "Nothing else fitted.", reason].filter(Boolean).join(" ") : reason,
    };
  });
}
