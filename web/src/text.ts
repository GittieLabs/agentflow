import type { RunStatus } from "./api";

export const STATUS_WORDS: Record<RunStatus, string> = {
  running: "Running",
  completed: "Completed",
  completed_with_errors: "Completed with errors",
  failed: "Failed",
  cancelled: "Stopped",
  interrupted: "Interrupted",
};

// Invisible characters, and ones that change the order text is shown in
const HIDDEN = /[\p{Cc}\p{Cf}\p{Co}\p{Cs}\p{Cn}\p{Zl}\p{Zp}\p{Default_Ignorable_Code_Point}\u2800]/gu;

/**
 * Show hidden characters as codes. A model chooses this text, and they could
 * disguise what a person is being asked to approve.
 */
export function visible(text: string): string {
  return text.replace(HIDDEN, (char) => {
    if (char === "\n") return char;
    const code = char.codePointAt(0)!.toString(16);
    return code.length > 4 ? `\\u{${code}}` : `\\u${code.padStart(4, "0")}`;
  });
}

export function asText(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value, null, 2) ?? "";
}

export function duration(from: string, to: string | number): string {
  const seconds = Math.max(0, (new Date(to).getTime() - new Date(from).getTime()) / 1000);
  if (!Number.isFinite(seconds)) return "";
  if (seconds < 10) return `${seconds.toFixed(1)}s`;
  if (seconds < 60) return `${Math.floor(seconds)}s`;
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? `${minutes}m ${Math.floor(seconds % 60)}s` : `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

export function day(time: string): string {
  const date = new Date(time);
  const daysAgo = (count: number) => {
    const other = new Date();
    other.setDate(other.getDate() - count);
    return other.toDateString() === date.toDateString();
  };
  if (daysAgo(0)) return "Today";
  if (daysAgo(1)) return "Yesterday";
  return date.toLocaleDateString(undefined, { day: "numeric", month: "long", year: "numeric" });
}

export const clock = (time: string) =>
  new Date(time).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
