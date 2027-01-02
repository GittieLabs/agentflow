/** Connecting to a server to see its tools. None of them is used. */
import { useRef, useState } from "react";
import { asApiError, call, type ApiError, type Edit, type Looked } from "./api";

export interface Looking {
  /** What was seen, and what it was seen with. */
  looked: { of: string; found: Looked } | null;
  problem: ApiError | null;
  busy: boolean;
  look: () => Promise<void>;
}

/** `of` changes when what was seen may no longer be so. */
export function useLook(what: { name: string } | { edit: Edit }, of: string): Looking {
  const [looked, setLooked] = useState<Looking["looked"]>(null);
  const [problem, setProblem] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const started = useRef(false); // Changes at once, so a second press does nothing
  const look = async () => {
    if (started.current) return;
    started.current = true;
    setBusy(true);
    setProblem(null);
    try {
      setLooked({ of, found: await call<Looked>("/api/servers/look", what) });
    } catch (error) {
      setProblem(asApiError(error));
    }
    started.current = false;
    setBusy(false);
  };
  return { looked, problem, busy, look };
}
