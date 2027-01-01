/** Reading what someone types about a web service. Kept the same as src/agentflow/tools/web_service.py. */

const KEY_NAMES = ["authorization", "apikey", "xapikey", "token", "accesstoken", "secret", "password", "key", "appid"];
const KEY_STARTS = /(^|\s)(sk-|sk_|ghp_|github_pat_|xox[a-z]-|AKIA|AIza|eyJ)\S{8,}/;

/** What agents can know a tool as. Empty if nothing in it can be used. */
export const toolName = (label: string) => label.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase()
  .replace(/[^a-z0-9]+/g, "_").replace(/^_/, "").slice(0, 60).replace(/_$/, "");

/** Whether something after the ? is usually a key. */
export const isKeyName = (name: string) => KEY_NAMES.includes(name.replace(/[-_]/g, "").toLowerCase());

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
    if (isKeyName(name) || KEY_STARTS.test(value)) found.keys.push(name);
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
