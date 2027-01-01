import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { expect, test } from "vitest";
import { useFill } from "./fill";

function Page({ interrupted = false }) {
  const target = useRef<HTMLDivElement>(null);
  const { filled, toggle } = useFill(target, interrupted);
  return (
    <div>
      <nav><a href="#x">Elsewhere</a></nav>
      <main>
        <p data-testid="above" />
        <p data-testid="already" ref={(element) => element?.setAttribute("inert", "")} />
        <div ref={target} data-testid="target">
          <button onClick={toggle}>{filled ? "Leave the full window" : "Fill the window"}</button>
          <input aria-label="Name" /><select aria-label="Choice"><option>a</option></select>
        </div>
      </main>
    </div>
  );
}
const inert = (element: Element) => element.hasAttribute("inert");

test("filling the window keeps what was typed, and nothing else can be reached", async () => {
  const { unmount } = render(<Page />);
  const [nav, above, already, target] = [screen.getByRole("navigation"), ...["above", "already", "target"].map((id) => screen.getByTestId(id))];
  await userEvent.type(screen.getByLabelText("Name"), "half");
  const button = screen.getByRole("button");
  await userEvent.click(button);
  expect([nav, above, already, target].map((each) => inert(each!))).toEqual([true, true, true, false]);
  expect(target!.classList.contains("filled")).toBe(true);
  expect(screen.getByLabelText<HTMLInputElement>("Name").value).toBe("half");

  screen.getByLabelText("Choice").focus();
  await userEvent.keyboard("{Escape}"); // This closes the list of choices
  expect(target!.classList.contains("filled")).toBe(true);

  screen.getByLabelText("Name").focus();
  await userEvent.keyboard("{Escape}");
  expect([nav, above, already, target].map((each) => inert(each!))).toEqual([false, false, true, false]);
  expect(document.activeElement).toBe(button);
  expect(button.textContent).toBe("Fill the window");
  expect(screen.getByLabelText<HTMLInputElement>("Name").value).toBe("half");

  await userEvent.click(button);
  unmount();
  expect(document.querySelectorAll("[inert]")).toHaveLength(0);
});

test("leaving the page while the window is filled lets go of everything", async () => {
  const beside = document.body.appendChild(document.createElement("aside"));
  const { unmount } = render(<Page />);
  await userEvent.click(screen.getByRole("button"));
  expect(inert(beside)).toBe(true);
  unmount();
  expect(inert(beside)).toBe(false);
  beside.remove();
});

test("what appears later can't be reached either", async () => {
  const { unmount } = render(<Page />);
  await userEvent.click(screen.getByRole("button"));
  const later = screen.getByRole("main").appendChild(document.createElement("p"));
  const outside = document.body.appendChild(document.createElement("aside"));
  await waitFor(() => expect([inert(later), inert(outside)]).toEqual([true, true]));
  await userEvent.click(screen.getByRole("button"));
  expect([inert(later), inert(outside)]).toEqual([false, false]);
  outside.remove();
  unmount();
});

test("something that has to be seen leaves the full window", async () => {
  const { rerender } = render(<Page />);
  await userEvent.click(screen.getByRole("button"));
  rerender(<Page interrupted />);
  expect(screen.getByRole("button").textContent).toBe("Fill the window");
  expect(document.querySelectorAll("[inert]")).toHaveLength(1); // The one that already was
});
