/** Keeping the page up to date. */
import { useCallback, useEffect, useRef, useState } from "react";
import { runPath, type RunState } from "./api";
import { addEvents, addTimes, addTotals, type RunEvent, type StepActivity, type StepTimes } from "./run";

const isVisible = () => document.visibilityState !== "hidden";

export function useVisible(): boolean {
  const [shown, setShown] = useState(isVisible);
  useEffect(() => {
    const update = () => setShown(isVisible());
    document.addEventListener("visibilitychange", update);
    return () => document.removeEventListener("visibilitychange", update);
  }, []);
  return shown;
}

/** Call something now, when the tab is shown or hidden, and every few seconds: fewer while it is hidden. */
export function usePolling(ask: () => Promise<void>, active: boolean) {
  const shown = useVisible();
  useEffect(() => {
    if (!active) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    const next = async () => {
      await ask();
      if (!stopped) timer = setTimeout(next, shown ? 3000 : 15_000);
    };
    void next();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [ask, active, shown]);
}

/** The time, for as long as it matters. */
export function useNow(active: boolean): number {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);
  return now;
}

export interface Watched {
  state: RunState | null;
  activity: StepActivity;
  totals: Record<string, number>;
  times: StepTimes;
  connection: "open" | "lost" | "missing";
}

const NOTHING: Watched = { state: null, activity: {}, totals: {}, times: {}, connection: "open" };

/** Follow a run. Give the component a key, so that each run starts afresh. */
export function useRun(id: string, onSignedOut: () => void): Watched {
  const shown = useVisible();
  const last = useRef(0);
  const [watched, setWatched] = useState(NOTHING);
  const [attempt, setAttempt] = useState(0);
  const ended = watched.state !== null && watched.state.run.status !== "running";
  const retry = useCallback(() => setAttempt((count) => count + 1), []);

  useEffect(() => {
    // Browsers allow only six connections to one address, so hidden tabs let go of theirs
    if (ended || !shown) return;
    const path = runPath(id, `stream?after=${last.current}`);
    const source = new EventSource(path);
    let timer: ReturnType<typeof setTimeout> | undefined;
    let left = false;
    const connection = (value: Watched["connection"]) =>
      setWatched((before) => (before.connection === value ? before : { ...before, connection: value }));

    source.addEventListener("events", (message) => {
      const events = (JSON.parse(message.data) as RunEvent[]).filter((event) => event.seq > last.current);
      if (!events.length) return;
      last.current = events.at(-1)!.seq;
      setWatched((before) => ({
        ...before, activity: addEvents(before.activity, events), totals: addTotals(before.totals, events),
        times: addTimes(before.times, events),
      }));
    });
    source.addEventListener("state", (message) => {
      const state = JSON.parse(message.data) as RunState;
      if (state.run.status !== "running") source.close();
      setWatched((before) => ({ ...before, state, connection: "open" }));
    });
    source.onopen = () => connection("open");
    source.onerror = async () => {
      connection("lost");
      if (source.readyState !== EventSource.CLOSED) return; // The browser is trying again
      const status = await probe(path);
      if (left) return;
      if (status === 404) connection("missing");
      else if (status === 401) onSignedOut();
      else timer = setTimeout(retry, 3000);
    };
    return () => {
      left = true;
      clearTimeout(timer);
      source.close();
    };
  }, [id, ended, shown, attempt, retry, onSignedOut]);

  return watched;
}

/** Find out why a stream failed, which browsers don't say. */
async function probe(path: string): Promise<number> {
  const stop = new AbortController();
  try {
    return (await fetch(path, { signal: stop.signal })).status;
  } catch {
    return 0;
  } finally {
    stop.abort();
  }
}
