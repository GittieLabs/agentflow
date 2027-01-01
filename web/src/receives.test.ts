import { describe, expect, it } from "vitest";
import type { Source } from "./api";
import { receive, stopReceiving, swap } from "./receives";
import { output, result, RUN, theRunsMessage } from "./steps";

const text: Source = { name: "tone", value: "Be kind", step: null, artifact: null };
const said = (inputs: Source[]) => inputs.map(({ name, value }) => `${name}: ${value}`);

describe("connecting", () => {
  it.each<[string, Source[], string[]]>([
    ["nothing", [], ["message: draft.text"]],
    ["the run's message", [theRunsMessage], ["message: draft.text"]],
    ["another output", [output("facts")], ["facts: facts.text", "draft: draft.text"]],
    ["a part that someone named", [output("facts", "notes")], ["notes: facts.text", "draft: draft.text"]],
    ["fixed text", [text], ["tone: Be kind", "draft: draft.text"]],
    ["the run's message and text", [output(RUN, "request"), text], ["draft: draft.text", "tone: Be kind"]],
    ["the run's message, which someone named", [output(RUN, "topic"), text], ["topic: draft.text", "tone: Be kind"]],
    ["this output already", [output("draft", "notes")], ["notes: draft.text"]],
    ["a named result of it", [result("draft", "title")], ["message: draft.artifacts.title"]],
    ["a part with its name", [output("facts", "draft"), text], ["draft: facts.text", "tone: Be kind", "draft-2: draft.text"]],
  ])("to a step that receives %s", (_, before, after) => expect(said(receive(before, "draft"))).toEqual(after));
});

it("stopping leaves the others, and the last one is the message again unless someone named it", () => {
  expect(said(stopReceiving([output("facts", "facts"), output("draft", "draft")], "draft"))).toEqual(["message: facts.text"]);
  expect(said(stopReceiving([output("facts", "notes"), output("draft", "draft")], "draft"))).toEqual(["notes: facts.text"]);
  expect(said(stopReceiving([text, output("draft", "draft"), result("draft", "title", "title")], "draft"))).toEqual(["tone: Be kind"]);
  expect(stopReceiving([output("draft")], "draft")).toEqual([]);
  expect(said(stopReceiving([output("facts", "facts")], "draft"))).toEqual(["facts: facts.text"]); // Nothing to stop
});

describe("one output in place of another", () => {
  it.each<[string, Source[], string[], string[]]>([
    ["as the message", [output("a")], ["b"], ["message: b.text"]],
    ["by several", [output("a")], ["b", "c"], ["b: b.text", "c: c.text"]],
    ["by none", [output("a", "a"), output("d", "d")], [], ["message: d.text"]],
    ["in its place, with a new name", [output("a", "a"), output("d", "d")], ["b"], ["b: b.text", "d: d.text"]],
    ["with the name that someone gave it", [output("a", "x"), output("d", "d")], ["b"], ["x: b.text", "d: d.text"]],
    ["when that is received already", [output("a", "a"), output("b", "b")], ["b"], ["message: b.text"]],
    ["but not its named results", [result("a", "title")], ["b"], ["message: a.artifacts.title"]],
    ["by the run's message", [output("a")], [RUN], ["message: "]],
  ])("%s", (_, before, to, after) => expect(said(swap(before, "a", to))).toEqual(after));
});
