import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, test } from "vitest";
import { App } from "./App";
import { serve } from "./testing";

const PROJECT = { name: "Helper", workflows: [], agents: [], problems: [], tool_labels: {}, restart_needed: [] };
const signedIn = {
  "GET /api/project": { body: PROJECT }, "GET /api/runs": { body: { runs: [] } },
};

test("a link with a token signs in and removes it from the address bar", async () => {
  history.replaceState(null, "", "/#token=abc_-1");
  const made = serve({ ...signedIn, "POST /api/session": { status: 204 } });
  render(<App />);
  expect(location.href).not.toContain("abc");
  await screen.findByRole("heading", { name: "Helper" });
  expect(made[0]).toEqual(["POST", "/api/session", { token: "abc_-1" }]);
});

test("without a token it asks for one, and says where to find it", async () => {
  const made = serve({
    ...signedIn, "GET /api/session": { status: 401, body: { message: "Sign in" } },
    "POST /api/session": (body) => body.token === "right"
      ? { status: 204 } : { status: 401, body: { message: "That isn't the right token." } },
  });
  render(<App />);
  const field = await screen.findByLabelText(/token/i);
  expect(screen.getByText(/link shown in the terminal/i)).toBeTruthy();
  await userEvent.type(field, "wrong{Enter}");
  expect((await screen.findByRole("alert")).textContent).toContain("isn't the right token");
  await userEvent.clear(field);
  await userEvent.type(field, " http://127.0.0.1:8400/#token=right {Enter}"); // The whole link works too
  await screen.findByRole("heading", { name: "Helper" });
  expect(made.filter(([method]) => method === "POST").at(-1)![2]).toEqual({ token: "right" });
});

test("already signed in", async () => {
  serve({ ...signedIn, "GET /api/session": { status: 204 } });
  render(<App />);
  await screen.findByRole("heading", { name: "Helper" });
});
