import { expect, it } from "vitest";
import { matches, subtitles, usedBy } from "./find";

it.each([
  ["FACT che", true], ["resume", true], ["Résumé", true], ["checker facts", true], ["  ", true], ["xyz", false], ["fact xyz", false],
])("finding %s", (query, found) => expect(matches(query, "Résumé fact-checker", "Checks facts")).toBe(found));

const writer = { name: "writer", description: "", file: "context/agents/writer.prompt.md" };
it.each([
  [{ description: "Plans an article" }, "Plans an article"],
  [{ description: "  " }, "writer.prompt.md"],
  [{ description: "Plans an article", same_name: ["context/agents/b.prompt.md"] }, "writer.prompt.md. Plans an article"],
  [{ same_name: ["context/agents/b.prompt.md"] }, "writer.prompt.md"],
])("what is under a name, for %j", (changes, said) => expect(subtitles([{ ...writer, ...changes }])).toEqual([said]));

it("adds the file when names differ only by capitals, spaces or dashes", () => {
  const named = (name: string, file: string) => ({ name, description: "Checks", file: `context/agents/${file}` });
  expect(subtitles([named("Fact checker", "a.prompt.md"), named("fact-checker", "b.prompt.md"), named("fact_checkers", "c.prompt.md")]))
    .toEqual(["a.prompt.md. Checks", "b.prompt.md. Checks", "Checks"]);
});

it.each([
  [[], "Not used"], [["writer"], "Used by writer"], [["writer", "editor"], "Used by writer and editor"],
  [["a", "b", "c", "d", "e"], "Used by a, b and 3 more"],
])("who uses shared text: %j", (names, said) => expect(usedBy(names as string[])).toBe(said));
