import { expect, test } from "vitest";
import { shownFor, stepsOf, wordsFor } from "./asking";
import { lines } from "./flow";
import { layout } from "./layout";

const member = (kind: string, name: string) => ({ kind, name });
const domain = (name: string, members: object[], otherwise: object | null = null) => ({ name, address: name, description: "", members, otherwise });
const PROJECT = {
  domains: [domain("sales", [member("agent", "quote"), member("workflow", "quote")]), domain("support", [member("agent", "refund"), member("agent", "answer")], member("agent", "answer"))],
  asking: { otherwise: member("agent", "answer") },
} as any;
const went = (kind: string | null, name: string | null, how = "model", why = "") => ({ kind, name, how, why }) as any;
const chosen = (...asked: any[]) => Object.entries(shownFor(stepsOf(PROJECT), asked)).filter(([, { words }]) => words === "Chosen").map(([id]) => id);

test("the places that a message can go to", () => {
  const steps = stepsOf(PROJECT);
  expect(steps.map(({ id, title, note }) => [id, title, note])).toEqual([
    [" message", "A message", ""], ["sales", "sales", "Domain"], ["sales/quote", "quote", "Agent"], ["sales/quote ", "quote", "Workflow"],
    ["support", "support", "Domain"], ["support/refund", "refund", "Agent"], ["support/answer", "answer", "Agent"], [" nothing", "Nothing fits", "Goes to answer"]]);
  expect(lines(steps).map(({ from, to, carries }) => [from, to, carries])).toEqual([
    [" message", "sales", null], [" message", "support", null], [" message", " nothing", null], ["sales", "sales/quote", null], ["sales", "sales/quote ", null],
    ["sales", " nothing", null], ["support", "support/refund", null], ["support", "support/answer", null]]); // It says itself who answers
  expect(layout(steps).boxes).toHaveLength(8);
});

test("someone outside a domain who answers for it has a box, and nobody does too", () => {
  const other = { ...PROJECT, domains: [domain("sales", [member("agent", "quote")], member("agent", "refund"))], asking: { otherwise: null } };
  expect(stepsOf(other).slice(-2).map(({ id, note }) => [id, note])).toEqual([["sales/ nothing", "Goes to refund"], [" nothing", "Nobody answers"]]);
});

test("which of them were chosen", () => {
  expect(chosen(went("domain", "support"), went("agent", "refund"))).toEqual([" message", "support", "support/refund"]);
  expect(chosen(went("domain", "sales"), went("workflow", "quote"))).toEqual([" message", "sales", "sales/quote "]);
  expect(chosen(went("agent", "answer", "nothing fits"))).toEqual([" message", " nothing"]);
  expect(chosen(went("domain", "sales"), went("agent", "answer", "nothing fits"))).toEqual([" message", "sales", " nothing"]);
  expect(chosen(went("domain", "support"), went("agent", "answer", "nothing fits"))).toEqual([" message", "support", "support/answer"]);
  expect(chosen(went(null, null, "nothing fits"))).toEqual([" message", " nothing"]);
  expect(chosen(went("domain", "gone"), went("agent", "refund"))).toEqual([" message"]);
  const shown = shownFor(stepsOf(PROJECT), [went("domain", "sales"), went("agent", "answer", "nothing fits")]);
  expect(shown[" message"]!.to).toEqual(["sales"]); // So the line straight to "nothing" isn't taken
  expect(shown.support).toEqual({ state: "not_chosen", words: "Not chosen" });
});

test("each choice in words", () => {
  const words = (...asked: any[]) => wordsFor(asked).map(({ went, to, said }) => [went, to, said]);
  expect(words(went("domain", "support", "rule", "The message contains “charge”"), went("agent", "refund", "model", "Money."))).toEqual([
    ["Went to", "support", "The message contains “charge”"], ["Then to", "refund", "It said: “Money.”"]]);
  expect(words(went("domain", "sales", "only one"), went("agent", "answer", "nothing fits", "Odd."))).toEqual([
    ["Went to", "sales", "The only one here"], ["Then to", "answer", "Nothing else fitted. It said: “Odd.”"]]);
  expect(words(went(null, null, "nothing fits"))).toEqual([["Nobody answers", null, "Nothing fits."]]);
  expect(words(went("domain", "support", "model"))).toEqual([["Went to", "support", ""]]);
});
