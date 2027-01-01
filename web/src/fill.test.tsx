import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useRef } from "react";
import { expect, test } from "vitest";
import { useFill } from "./fill";

function Page() {
  const target = useRef<HTMLDivElement>(null);
  const { filled, toggle } = useFill(target);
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
