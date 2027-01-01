import { expect, test } from "vitest";
import { add, chosenAs, partsOf, remove, type Part } from "./answer";

const find = (answer: unknown, place: string) => partsOf(answer).find((part) => part.place === place)!;
const plain = (parts: Part[]) => parts.map(({ place, name, value, can }) => [place, name, value, can]);

test("each part of an answer has its place, a name and a short value", () => {
  expect(plain(partsOf({ current: { temp_c: 21.5, sunny: true, note: null, text: "x".repeat(200) }, empty: {} }))).toEqual([
    ["current", "current", "4 parts", true], ["current.temp_c", "temp_c", "21.5", true], ["current.sunny", "sunny", "Yes", true],
    ["current.note", "note", "Empty", true], ["current.text", "text", `${"x".repeat(80)}…`, true], ["empty", "empty", "No parts", true],
  ]);
});

test("a name that is taken gets a number", () => {
  const answer = { current: { temp_c: 1 }, later: { temp_c: 2 } };
  const one = add(null, find(answer, "current.temp_c"));
  expect(one).toEqual([{ name: "temp_c", from: "current.temp_c", each: null }]);
  const two = add(one, find(answer, "later.temp_c"));
  expect(two[1]).toEqual({ name: "temp_c-2", from: "later.temp_c", each: null });
  expect(chosenAs(two, find(answer, "later.temp_c"))).toBe("temp_c-2");
  expect(chosenAs(one, find(answer, "later.temp_c"))).toBeNull();
  expect(remove(two, find(answer, "current.temp_c"))).toEqual([two[1]]);
  expect(remove(one, find(answer, "current.temp_c"))).toBeNull();
});

test("a part of a list's items is taken from each, and a second one joins it", () => {
  const answer = { data: { results: [{ title: "a", link: { url: "b" } }, { title: "c", link: { url: "d" } }] } };
  const title = find(answer, "data.results.0.title");
  const one = add(null, title);
  expect(one).toEqual([{ name: "results", from: "data.results", each: [{ name: "title", from: "title" }] }]);
  const two = add(one, find(answer, "data.results.0.link.url"));
  expect(two).toEqual([{ name: "results", from: "data.results", each: [{ name: "title", from: "title" }, { name: "url", from: "link.url" }] }]);
  expect(chosenAs(two, title)).toBe("title");
  expect(remove(two, title)).toEqual([{ name: "results", from: "data.results", each: [{ name: "url", from: "link.url" }] }]);
  expect(remove(one, title)).toBeNull();
  expect(chosenAs(two, find(answer, "data.results"))).toBeNull(); // Only parts of it are
  // The same part of a later item is the same choice
  expect(find(answer, "data.results.1.title").can).toBe(false);
  expect(find(answer, "data.results.1.title").why).toBeUndefined();
});

test("an answer that is a list", () => {
  expect(add(null, find([{ id: 1 }], "0.id"))).toEqual([{ name: "items", from: ".", each: [{ name: "id", from: "id" }] }]);
  expect(find([1, 2], ".")).toMatchObject({ name: "items", value: "2 items", can: true });
});

test("what the form had before is kept", () => {
  const part = find({ a: 1 }, "a");
  expect(add([{ name: "", from: "", each: null }], part)).toEqual([{ name: "a", from: "a", each: null }]); // Nothing was typed in it
  expect(add([{ name: "", from: "b.c", each: null }], part)).toEqual([{ name: "c", from: "b.c", each: null }, { name: "a", from: "a", each: null }]);
});

test("what can't be chosen says why", () => {
  const parts = partsOf({ "a.b": { c: 1 }, "": 2, rows: [[1, 2], [3]] });
  expect(parts.find(({ label }) => label === "a.b")).toMatchObject({ can: false, why: "It can't be chosen, because its name has a dot in it." });
  expect(parts.find(({ label }) => label === "No name")).toMatchObject({ can: false, why: "It can't be chosen, because it has no name." });
  expect(parts.find(({ place }) => place === "rows.0")).toMatchObject({ can: false, why: "It can't be chosen, because it is a list in a list." });
  expect(parts.find(({ place }) => place === "rows")!.can).toBe(true);
});

test("names are made usable", () => {
  expect(find({ "température °C": 1 }, "température °C").name).toBe("temperature-C");
  expect(find({ "天気": 1 }, "天気").name).toBe("part");
});

test("a part that isn't in every item says so", () => {
  const answer = [{ id: 1, tag: "a" }, { id: 2 }];
  expect(find(answer, "0.tag").why).toBe("It isn't in every item, and the tool fails when it is missing.");
  expect(find(answer, "0.tag").can).toBe(true);
  expect(find(answer, "0.id").why).toBeUndefined();
});

test("only the start of a long list is shown", () => {
  const parts = partsOf({ rows: Array.from({ length: 200 }, (_, id) => ({ id })) });
  expect(parts.filter(({ label }) => label.startsWith("Item "))).toHaveLength(20);
  expect(parts.at(-1)).toMatchObject({ label: "180 more", can: false });
  expect(partsOf(Object.fromEntries(Array.from({ length: 5000 }, (_, n) => [`k${n}`, n]))).length).toBeLessThan(1002);
});
