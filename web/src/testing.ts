import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

/** Stands in for the browser's, which jsdom doesn't have. */
export class FakeEventSource {
  static open: FakeEventSource[] = [];
  static CLOSED = 2;
  readyState = 1;
  onerror: (() => void) | null = null;
  onopen: (() => void) | null = null;
  private listeners: Record<string, ((event: MessageEvent) => void)[]> = {};

  constructor(public url: string) {
    FakeEventSource.open.push(this);
  }
  addEventListener(type: string, listener: (event: MessageEvent) => void) {
    (this.listeners[type] ??= []).push(listener);
  }
  send(type: string, data: unknown) {
    for (const listener of this.listeners[type] ?? []) {
      listener(new MessageEvent(type, { data: JSON.stringify(data) }));
    }
  }
  close() {
    this.readyState = 2;
    FakeEventSource.open = FakeEventSource.open.filter((source) => source !== this);
  }
}

vi.stubGlobal("EventSource", FakeEventSource);
vi.stubGlobal("ResizeObserver", class { observe() {} unobserve() {} disconnect() {} });
Element.prototype.scrollIntoView = () => {};

/** What an agent or workflow is called, and where it is. */
export const named = (name: string, kind: "agents" | "workflows" = "agents") => ({
  name, address: name, file: `context/${kind}/${name}.${kind === "agents" ? "prompt" : "workflow"}.md`, same_name: [] as string[],
});

type Answer = { status?: number; body?: unknown };

/** Answers requests, and returns those made as [method, path, body]. */
export function serve(answers: Record<string, Answer | ((body: any) => Answer)>) {
  const made: [string, string, unknown][] = [];
  vi.stubGlobal("fetch", async (path: string, options: RequestInit = {}) => {
    const method = options.method ?? "GET";
    const body = options.body ? JSON.parse(String(options.body)) : undefined;
    made.push([method, path, body]);
    const found = answers[`${method} ${path}`] ?? { status: 404, body: { message: "Nothing here" } };
    const { status = 200, body: reply } = typeof found === "function" ? found(body) : found;
    return new Response(reply === undefined ? null : JSON.stringify(reply), { status });
  });
  return made;
}

afterEach(() => {
  cleanup();
  FakeEventSource.open = [];
  history.replaceState(null, "", "/");
});
