import { memo, useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

const LONGEST = 200_000; // Longer text would hold up the page

/** The text inside an element, to compare a link's words with its address. */
function wordsIn(children: ReactNode): string {
  return Array.isArray(children) ? children.map(wordsIn).join("") : typeof children === "string" ? children : "";
}

function hostOf(address: string): string {
  try {
    return new URL(address).host;
  } catch {
    return "";
  }
}

const COMPONENTS: Components = {
  // The page has headings of its own above these
  h1: ({ children }) => <h4 className="first">{children}</h4>,
  h2: ({ children }) => <h4>{children}</h4>,
  h3: ({ children }) => <h5>{children}</h5>,
  h4: ({ children }) => <h6>{children}</h6>,
  h5: ({ children }) => <h6>{children}</h6>,
  // A model chooses the address, so loading it could send what the run knows to anyone
  img: ({ alt }) => <span className="quiet">[Image not shown{alt && `: ${alt}`}]</span>,
  a: ({ href, children }) => {
    const host = hostOf(href ?? "");
    if (!host) return <>{children}</>; // Nothing on this page, or removed because it wasn't safe
    return (
      <>
        <a href={href} title={href} target="_blank" rel="noopener noreferrer">{children}</a>
        {!wordsIn(children).includes(host) && <span className="quiet"> ({host})</span>}
      </>
    );
  },
  table: ({ children }) => <div className="table"><table>{children}</table></div>,
};
const PLUGINS = [remarkGfm];

function isMarkdown(text: string): boolean {
  if (text.length > LONGEST) return false;
  if (!/^\s*[[{]/.test(text)) return true;
  try {
    JSON.parse(text);
    return false;
  } catch {
    return true;
  }
}

interface Props {
  text: string;
  /** Whether to offer the text as it was written. */
  original?: boolean;
}

/** Text from a model, formatted. HTML in it is shown as text, and images aren't loaded. */
export const Markdown = memo(function Markdown({ text, original = false }: Props) {
  const [asWritten, setAsWritten] = useState(false);
  const formatted = isMarkdown(text);
  return (
    <>
      {formatted && !asWritten
        ? <div className="markdown"><ReactMarkdown remarkPlugins={PLUGINS} components={COMPONENTS}>{text}</ReactMarkdown></div>
        : <pre className="prose">{text}</pre>}
      {original && formatted && (
        <button className="plain" onClick={() => setAsWritten(!asWritten)}>
          {asWritten ? "Show formatted" : "Show original"}
        </button>
      )}
    </>
  );
});
