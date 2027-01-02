/** Rules that send a message somewhere by its words. */
import type { Rule } from "./api";

const isSame = (one: Rule, other: Rule) =>
  one.goes_to === other.goes_to && one.written === other.written && JSON.stringify(one.words) === JSON.stringify(other.words);

/** Words from text with commas between them. */
export const wordsIn = (typed: string) => typed.split(",").map((word) => word.trim()).filter(Boolean);

/** Whether the form can change a rule. One with a comma in a word would be taken apart. */
export const isPlain = ({ written, words }: Rule) => written === null && !words.some((word) => word.includes(","));

const LONGER: Record<string, string> = {
  help: "helpful", content: "contentment", order: "border", late: "later", art: "start", cost: "costume", price: "priceless", car: "card", ship: "friendship", bill: "billion" };

/** A warning about a short word, which is part of others too. */
export function alsoFits(words: string[]): string {
  const known = words.find((word) => LONGER[word.toLowerCase()]);
  const short = words.find((word) => /^[\p{L}\p{N}]{1,4}$/u.test(word));
  const what = known ? `“${LONGER[known.toLowerCase()]}”` : short && `longer words with “${short}” in them`;
  if (!what) return "";
  return known ? `This also fits ${what}. Use longer words if that's too much.` : `This also fits ${what}.`;
}

/** Move changes to a list to a newer file: what was added and removed here, and what others did there. */
export function rebaseList<T>(mine: T[], base: T[] = [], now: T[] = []): T[] {
  const has = (list: T[], one: T) => list.some((each) => JSON.stringify(each) === JSON.stringify(one));
  if (JSON.stringify(base) === JSON.stringify(now)) return mine; // Its order may be what changed
  return [...now.filter((each) => has(mine, each) || !has(base, each)), ...mine.filter((each) => !has(base, each) && !has(now, each))];
}

/** Move changes to rules to a newer file, where others may have added, moved or removed some. */
export function rebaseRules(rows: Rule[], base: Rule[], now: Rule[]): Rule[] {
  const taken = new Set<number>();
  const next = rows.flatMap((row): Rule[] => {
    const before = row.was === null ? undefined : base[row.was];
    if (!before) return [{ ...row, was: null }];
    const at = now.findIndex((each, index) => !taken.has(index) && isSame(each, before));
    if (at >= 0) {
      taken.add(at);
      return [{ ...row, was: at }];
    }
    // They removed or changed it. What was changed here is still wanted
    return isSame(row, before) || row.written !== null ? [] : [{ ...row, was: null }];
  });
  const known = [...base];
  now.forEach((each, index) => {
    const at = known.findIndex((one) => isSame(one, each));
    if (at >= 0) {
      known.splice(at, 1);
      return;
    }
    // Something new of theirs goes after what it is after there
    const before = Math.max(...next.map(({ was }) => was ?? -1).filter((was) => was < index), -1);
    next.splice(next.findIndex(({ was }) => was !== null && was === before) + 1, 0, { ...each, was: index });
  });
  return next;
}
