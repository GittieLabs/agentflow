/** Finding things in the sidebar, and telling them apart. */
import { inWords } from "./steps";

/** Without capitals or accents. */
const plain = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** Whether every word is somewhere in the fields. */
export function matches(query: string, ...fields: string[]): boolean {
  const all = plain(fields.join("\n"));
  return plain(query).split(/\s+/).every((word) => all.includes(word));
}

export const baseName = (file: string) => file.slice(file.lastIndexOf("/") + 1);

interface Item {
  name: string;
  description?: string;
  file: string;
  same_name?: string[];
}

/** What to show under each name: what it is for, and its file if the name isn't enough. */
export function subtitles(items: Item[]): string[] {
  const alike = (name: string) => plain(name).replace(/[\s_-]/g, "");
  const names = items.map(({ name }) => alike(name));
  return items.map(({ name, description = "", file, same_name = [] }) => {
    const about = description.trim();
    const unclear = same_name.length > 0 || names.filter((other) => other === alike(name)).length > 1;
    if (!about) return baseName(file);
    return unclear ? `${baseName(file)}. ${about}` : about;
  });
}

/** Say which agents use some shared text. */
export function usedBy(agents: string[]): string {
  if (!agents.length) return "Not used";
  return `Used by ${inWords(agents.length > 3 ? [...agents.slice(0, 2), `${agents.length - 2} more`] : agents)}`;
}

/** What an address leads to: a name, or a file if others have the same name. */
export const findAt = <T extends { name: string; file: string; address?: string }>(items: T[], address: string): T | undefined =>
  items.find((item) => item.address === address) ?? items.find(({ name }) => name === address) ?? items.find(({ file }) => file === address);
