import { Fragment } from "react";

/** Text with regex matches wrapped in <mark>, rendered as React text nodes (never HTML). */
export function Highlighted({ text, re }: { text: string; re: RegExp | null }) {
  if (!re) return <>{text}</>;
  const parts: React.ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(re)) {
    parts.push(<Fragment key={`t${last}`}>{text.slice(last, m.index)}</Fragment>);
    parts.push(
      <mark key={`m${m.index}`} className="rounded-sm bg-yellow-300/70 px-0.5 text-inherit dark:bg-yellow-400/40">
        {m[0]}
      </mark>,
    );
    last = m.index! + m[0].length;
  }
  parts.push(<Fragment key="end">{text.slice(last)}</Fragment>);
  return <>{parts}</>;
}
