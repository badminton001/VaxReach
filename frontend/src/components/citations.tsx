"use client";

import { ExternalLink } from "lucide-react";
import { Fragment, useEffect, useRef } from "react";

import { CATEGORY_LABEL, cn } from "@/lib/format";
import type { Citation } from "@/lib/types";
import { Badge } from "./ui";

const CITE = /\[(\d{1,3}(?:\s*[,;]\s*\d{1,3})*)\]/g;

/**
 * Text with `[n]` citation markers turned into buttons. `[n]` refers to
 * `citations[n-1]` in the answer, in every talking point and in every recommended
 * action alike (numbering is shared across the whole result).
 */
export function CitedText({
  text,
  citations,
  onCite,
  className,
}: {
  text: string;
  citations: Citation[];
  onCite?: (n: number) => void;
  className?: string;
}) {
  const parts: React.ReactNode[] = [];
  let last = 0;
  for (const match of text.matchAll(CITE)) {
    const start = match.index ?? 0;
    if (start > last) parts.push(text.slice(last, start));
    const numbers = match[1].split(/[,;]/).map((x) => Number.parseInt(x.trim(), 10));
    parts.push(
      <span key={start} className="whitespace-nowrap">
        {numbers.map((n) => {
          const c = citations.find((x) => x.n === n);
          if (!c) return <Fragment key={n}>[{n}]</Fragment>;
          return (
            <button
              key={n}
              type="button"
              onClick={() => onCite?.(n)}
              title={`${c.title} (${c.publisher})`}
              aria-label={`Citation ${n}: ${c.title}, ${c.publisher}`}
              className="mx-px inline-flex min-w-5 items-center justify-center rounded bg-brand-100 px-1 align-baseline font-mono text-xs leading-4 font-semibold text-brand-800 hover:bg-brand-200 focus-visible:bg-brand-200"
            >
              {n}
            </button>
          );
        })}
      </span>,
    );
    last = start + match[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return <span className={cn("whitespace-pre-line", className)}>{parts}</span>;
}

/** The evidence panel: every cited passage with its source. `highlight` scrolls to
 * and flashes one entry (set when a `[n]` is clicked). */
export function CitationList({
  citations,
  highlight,
  highlightKey,
  scope,
}: {
  citations: Citation[];
  highlight?: number | null;
  /** Changes on every click so that clicking the same number again flashes again. */
  highlightKey?: number;
  scope: string;
}) {
  const refs = useRef<Record<number, HTMLLIElement | null>>({});
  useEffect(() => {
    if (!highlight) return;
    const el = refs.current[highlight];
    if (!el) return;
    el.scrollIntoView({ block: "nearest", behavior: "smooth" });
    el.classList.remove("animate-flash");
    void el.offsetWidth; // restart the animation
    el.classList.add("animate-flash");
    el.focus({ preventScroll: true });
  }, [highlight, highlightKey]);

  return (
    <ol className="space-y-3" aria-label="Cited passages">
      {citations.map((c) => (
        <li
          key={`${scope}-${c.n}`}
          id={`cite-${scope}-${c.n}`}
          ref={(el) => {
            refs.current[c.n] = el;
          }}
          tabIndex={-1}
          className={cn(
            "rounded-md border p-3 outline-none",
            highlight === c.n ? "border-amber-300 bg-amber-50/40" : "border-slate-200 bg-white",
          )}
        >
          <div className="flex items-start gap-2">
            <span className="mt-0.5 inline-flex min-w-6 justify-center rounded bg-brand-100 px-1 font-mono text-xs font-semibold text-brand-800">
              {c.n}
            </span>
            <div className="min-w-0 flex-1">
              <a
                href={c.url}
                target="_blank"
                rel="noopener noreferrer"
                className="group inline-flex items-start gap-1 text-sm font-medium text-slate-900 hover:text-brand-800 hover:underline"
              >
                {c.title}
                <ExternalLink className="mt-0.5 size-3.5 shrink-0 text-slate-500 group-hover:text-brand-700" aria-hidden />
                <span className="sr-only">(opens the source in a new tab)</span>
              </a>
              <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                <span className="font-medium text-slate-600">{c.publisher}</span>
                {c.section && <span>· {c.section}</span>}
                <Badge tone={c.category === "communication" ? "violet" : c.category === "interventions" ? "sky" : "brand"}>
                  {CATEGORY_LABEL[c.category] ?? c.category}
                </Badge>
                {typeof c.score === "number" && <span className="tabular-nums">score {c.score.toFixed(2)}</span>}
              </div>
              <blockquote className="mt-2 border-l-2 border-slate-200 pl-3 text-sm whitespace-pre-line text-slate-700">
                {c.snippet}
              </blockquote>
              <p className="mt-1 font-mono text-xs text-slate-500">{c.chunk_id}</p>
            </div>
          </div>
        </li>
      ))}
    </ol>
  );
}
