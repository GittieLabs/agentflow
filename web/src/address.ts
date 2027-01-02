/** Reading what someone types about a web service. Kept the same as src/agentflow/tools/web_service.py. */

const KEY_ENDS = /(authorization|apikey|accesskey|token|secret|password|signature|cookie|credentials?)$/;
const KEY_WORDS = ["auth", "pwd", "sig"];
const BEFORE_KEY = ["api", "access", "app", "auth", "private", "secret", "subscription"];
const KEY_STARTS = /(?<![A-Za-z0-9])((sk-|sk_|ghp_|gho_|github_pat_|glpat-|hf_|xox[a-z]-|AKIA|AIza|eyJ)\S{8,}|(bot)?\d{6,}:[\w-]{30,})/;
const RANDOM = /(?=[\w+=]{0,60}[A-Za-z])(?=(?:[A-Za-z_+=]{0,60}\d){3})[A-Za-z0-9_+=]{20,}/;
const wordsIn = (name: string) => (name.match(/[A-Z]+(?![a-z])|[A-Z]?[a-z]+/g) ?? [""]).map((word) => word.toLowerCase());

/** What agents can know a tool as. Empty if nothing in it can be used. */
export const toolName = (label: string) => label.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase()
  .replace(/[^a-z0-9]+/g, "_").replace(/^_/, "").slice(0, 60).replace(/_$/, "");

/** Whether something after the ? is usually a key. */
export function isKeyName(name: string): boolean {
  const words = wordsIn(name);
  const last = words.at(-1)!;
  return KEY_ENDS.test(last) || KEY_WORDS.includes(last) || (words.length === 1 && ["key", "appid"].includes(last))
    || (last === "key" && words.some((word) => BEFORE_KEY.includes(word)));
}

/** Whether this can be a variable's name, and isn't more likely to be a key. */
export const isVariable = (name: string) => /^[A-Za-z_][A-Za-z0-9_]{0,99}$/.test(name) && !KEY_STARTS.test(name)
  && !(name.length >= 16 && /[a-z]/.test(name) && /\d/.test(name));

/** The inputs in an address, such as {city}. */
export const namesIn = (address: string) =>
  [...new Set([...address.matchAll(/\{([A-Za-z0-9][\w-]*)\}/g)].map((found) => found[1]!))];

export interface Split {
  address: string;
  /** Names and values. */
  always: [string, string][];
  /** Only the names, so that no key is kept. */
  keys: string[];
  /** The names there, and the inputs that go there, as in ?q={words}. */
  inputs: [string, string][];
}

/** Take an address apart, as people paste it from documentation. */
export function splitAddress(text: string): Split {
  const at = text.indexOf("?");
  const found: Split = { address: at < 0 ? text : text.slice(0, at), always: [], keys: [], inputs: [] };
  if (at < 0) return found;
  for (const [name, value] of new URLSearchParams(text.slice(at + 1).replace(/#.*$/s, ""))) {
    const input = /^\{([A-Za-z0-9][\w-]*)\}$/.exec(value)?.[1];
    if (!name) continue;
    if (isKeyName(name) || KEY_STARTS.test(value) || (wordsIn(name).includes("key") && RANDOM.test(value))) found.keys.push(name);
    else if (input) found.inputs.push([name, input]);
    else found.always.push([name, value]);
  }
  return found;
}

const isPlain = (typed: string) => typed === "true" || typed === "false"
  || (/^-?\d+(\.\d+)?$/.test(typed) && String(Number(typed)) === typed);

/** What is sent in a message for some typed text: numbers, and yes or no, are themselves unless they are in quotes. */
export function valueFrom(typed: string): string | number | boolean {
  const quoted = /^"(.*)"$/s.exec(typed)?.[1];
  if (quoted !== undefined && isPlain(quoted)) return quoted;
  return !isPlain(typed) ? typed : typed === "true" || typed === "false" ? typed === "true" : Number(typed);
}

/** The text that gives this value. */
export const typedFrom = (value: string | number | boolean) =>
  (typeof value === "string" && isPlain(value) ? `"${value}"` : String(value));
