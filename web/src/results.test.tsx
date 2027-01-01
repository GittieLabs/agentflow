import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { Results } from "./Results";

const show = (values: Record<string, unknown>) => render(<Results results={Object.entries(values).map(([name, value]) => ({ name, value }))} />);
const part = (name: string) => screen.getByRole("heading", { name }).parentElement!;

test("each kind is shown for people", () => {
  show({ title: "A **fine** title", ready: true, sent: false, words: 1200.5, verdict: "not yet", summary: null, none: [], blank: "" });
  expect(part("title").querySelector("strong")!.textContent).toBe("fine");
  const said = (name: string) => part(name).textContent!.slice(name.length);
  expect(["ready", "sent", "words", "verdict", "summary", "none", "blank"].map(said)).toEqual(
    ["Yes", "No", "1200.5", "not yet", "Left out", "An empty list", "Empty"]);
});

test("a list has numbered items, and their parts have names", () => {
  show({ sections: [{ heading: "Tea", words: 100, done: false, note: null }, { heading: "Milk", words: 20, done: true, note: "Warm" }], tags: ["a", "b"] });
  const items = within(part("sections")).getAllByRole("listitem");
  expect(items).toHaveLength(2);
  expect(items[0]!.closest("ol")).toBeTruthy();
  const pairs = (item: HTMLElement) => [...item.querySelectorAll("dl > div")].map((row) => [...row.children].map(({ textContent }) => textContent));
  expect(pairs(items[0]!)).toEqual([["heading", "Tea"], ["words", "100"], ["done", "No"], ["note", "Left out"]]);
  expect(pairs(items[1]!)).toEqual([["heading", "Milk"], ["words", "20"], ["done", "Yes"], ["note", "Warm"]]);
  expect(within(part("tags")).getAllByRole("listitem").map(({ textContent }) => textContent)).toEqual(["a", "b"]);
});

test("a long list is shown 50 at a time", async () => {
  show({ items: Array.from({ length: 120 }, (_, index) => `item ${index + 1}`) });
  const count = () => screen.getAllByRole("listitem").length;
  expect(count()).toBe(50);
  await userEvent.click(screen.getByRole("button", { name: "Show 50 more of 70" }));
  expect(count()).toBe(100);
  expect(document.activeElement!.textContent).toBe("item 51"); // Where reading goes on
  await userEvent.click(screen.getByRole("button", { name: "Show the last 20" }));
  expect(count()).toBe(120);
  expect(document.activeElement!.textContent).toBe("item 101");
  expect(screen.queryByRole("button")).toBeNull();
});

test("values are never shown as HTML", () => {
  const html = "<img src=x onerror=alert(1)><b>bold</b>";
  show({ title: html, sections: [{ [html]: html }], [html]: "x", verdict: "![a](http://evil.example/x.png)" });
  expect(document.querySelector("img, b")).toBeNull();
  expect(screen.getAllByText(/<b>bold<\/b>/).length).toBeGreaterThan(2);
});
