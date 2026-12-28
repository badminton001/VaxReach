"use client";

import { BookOpenText, ExternalLink, MessageSquareText, Search } from "lucide-react";
import { useMemo, useState } from "react";

import { CitationList, CitedText } from "@/components/citations";
import { useHealth } from "@/components/providers";
import { Badge, Button, Card, EmptyState, ErrorNotice, Notice, PageHeader, Spinner, Tabs } from "@/components/ui";
import { api, toApiError, type ApiError } from "@/lib/api";
import { BARRIER_LABEL, CATEGORY_LABEL, cn } from "@/lib/format";
import type { DocumentsResponse, QAResponse, SearchResponse } from "@/lib/types";
import { useApi } from "@/lib/use-api";

const EXAMPLES = [
  "Can the flu shot give you the flu?",
  "Who should not get the nasal spray flu vaccine?",
  "Is it too late to get a flu vaccine in December?",
  "How do I respond to someone who says they never get the flu?",
];

type Mode = "qa" | "search";

export function KnowledgeView() {
  const { capability } = useHealth();
  const qa = capability("qa");
  const search = capability("knowledge_search");
  const [mode, setMode] = useState<Mode>("qa");
  const effective: Mode = mode === "qa" && !qa.available && search.available ? "search" : mode;

  return (
    <div className="mx-auto max-w-7xl p-4 sm:p-6">
      <PageHeader
        title="Knowledge base"
        description="Ask the guidance directly. Answers come only from the indexed public-health documents and cite the passages they use; when the documents do not answer the question, it says so."
      />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="space-y-4">
          <Tabs
            label="Mode"
            value={effective}
            onChange={(m) => setMode(m as Mode)}
            tabs={[
              { id: "qa", label: <><MessageSquareText className="size-4" aria-hidden /> Answer with citations</>, disabled: !qa.available },
              { id: "search", label: <><Search className="size-4" aria-hidden /> Search only (no language model)</>, disabled: !search.available },
            ]}
          />
          {!qa.available && (
            <Notice tone="warning">
              <span className="font-medium">Answers are not available.</span> {qa.reason}
              {search.available && " Search-only mode still works."}
            </Notice>
          )}
          {effective === "search" && !search.available ? (
            <Notice tone="warning"><span className="font-medium">Search is not available.</span> {search.reason}</Notice>
          ) : (
            <Ask mode={effective} key={effective} disabled={effective === "qa" ? !qa.available : !search.available} method={search.method} />
          )}
        </div>
        <Documents />
      </div>
    </div>
  );
}

function Filters({ barriers, setBarriers }: { barriers: string[]; setBarriers: (b: string[]) => void }) {
  return (
    <fieldset className="flex flex-wrap items-center gap-1.5">
      <legend className="sr-only">Limit to passages about a barrier</legend>
      <span className="text-xs text-slate-500">Limit to:</span>
      {Object.entries(BARRIER_LABEL).map(([code, label]) => {
        const on = barriers.includes(code);
        return (
          <button
            key={code}
            type="button"
            aria-pressed={on}
            onClick={() => setBarriers(on ? barriers.filter((b) => b !== code) : [...barriers, code])}
            className={cn("rounded-full px-2 py-0.5 text-xs ring-1 ring-inset", on ? "bg-brand-700 text-white ring-brand-700" : "bg-white text-slate-600 ring-slate-300 hover:bg-slate-50")}
          >
            {label}
          </button>
        );
      })}
    </fieldset>
  );
}

function Ask({ mode, disabled, method }: { mode: Mode; disabled: boolean; method?: string | null }) {
  const [question, setQuestion] = useState("");
  const [barriers, setBarriers] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [answer, setAnswer] = useState<QAResponse | null>(null);
  const [results, setResults] = useState<SearchResponse | null>(null);
  const [highlight, setHighlight] = useState<{ n: number; key: number } | null>(null);

  const submit = async (q: string) => {
    if (!q.trim() || disabled) return;
    setQuestion(q);
    setBusy(true);
    setError(null);
    const body = { question: q.trim(), top_k: 5, filters: barriers.length ? { barrier_codes: barriers } : undefined };
    try {
      if (mode === "qa") {
        setResults(null);
        setAnswer(await api.post<QAResponse>("/api/v1/qa", body));
      } else {
        setAnswer(null);
        setResults(await api.post<SearchResponse>("/api/v1/kb/search", body));
      }
    } catch (e) {
      setError(toApiError(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <Card>
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            void submit(question);
          }}
        >
          <label htmlFor="kb-question" className="text-sm font-medium text-slate-800">
            {mode === "qa" ? "Question" : "Search the documents"}
          </label>
          <div className="flex gap-2">
            <input
              id="kb-question"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              disabled={disabled}
              placeholder="e.g. Can the flu shot give you the flu?"
              className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-3 py-2 text-sm"
            />
            <Button type="submit" variant="primary" loading={busy} disabled={disabled || !question.trim()}>
              {mode === "qa" ? "Ask" : "Search"}
            </Button>
          </div>
          <Filters barriers={barriers} setBarriers={setBarriers} />
          <div className="flex flex-wrap gap-1.5">
            {EXAMPLES.map((q) => (
              <button key={q} type="button" disabled={disabled || busy} onClick={() => void submit(q)} className="rounded-md bg-slate-100 px-2 py-1 text-xs text-slate-700 hover:bg-slate-200 disabled:opacity-50">
                {q}
              </button>
            ))}
          </div>
          {mode === "search" && method && <p className="text-xs text-slate-500">Retrieval: {method}</p>}
        </form>
      </Card>

      {error && <ErrorNotice error={error} onRetry={() => void submit(question)} />}
      {busy && <Spinner label={mode === "qa" ? "Searching and writing the answer…" : "Searching…"} />}

      {answer && !busy && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
          <Card
            title="Answer"
            actions={
              <div className="flex gap-1">
                {answer.abstained ? <Badge tone="amber">Not in the documents</Badge> : answer.grounded ? <Badge tone="emerald">Grounded</Badge> : <Badge tone="amber">Not grounded</Badge>}
                <Badge>{answer.retrieval.method} · top {answer.retrieval.top_k}</Badge>
              </div>
            }
          >
            <p className="text-sm leading-6 text-slate-800">
              <CitedText text={answer.answer} citations={answer.citations} onCite={(n) => setHighlight({ n, key: Date.now() })} />
            </p>
            {answer.abstain_reason && <p className="mt-2 text-xs text-slate-500">Reason: {answer.abstain_reason}</p>}
          </Card>
          <Card title={`Evidence (${answer.citations.length})`} bodyClassName="max-h-[70dvh] overflow-y-auto">
            {answer.citations.length ? (
              <CitationList citations={answer.citations} highlight={highlight?.n} highlightKey={highlight?.key} scope="qa" />
            ) : (
              <p className="text-sm text-slate-500">No passage is cited.</p>
            )}
          </Card>
        </div>
      )}

      {results && !busy && (
        <Card title={`${results.passages.length} passages`} actions={<Badge>{results.method}</Badge>}>
          {results.passages.length === 0 ? (
            <p className="text-sm text-slate-500">Nothing matched.</p>
          ) : (
            <ol className="space-y-3">
              {results.passages.map((p) => (
                <li key={p.chunk_id} className="rounded-md border border-slate-200 p-3">
                  <div className="flex items-start gap-2">
                    <span className="font-mono text-xs text-slate-500">{p.rank}</span>
                    <div className="min-w-0">
                      <a href={p.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-sm font-medium text-slate-900 hover:text-brand-800 hover:underline">
                        {p.title} <ExternalLink className="size-3.5 text-slate-500" aria-hidden />
                      </a>
                      <div className="mt-0.5 flex flex-wrap gap-1.5 text-xs text-slate-500">
                        <span>{p.publisher}</span>
                        {p.section && <span>· {p.section}</span>}
                        <Badge>{CATEGORY_LABEL[p.category] ?? p.category}</Badge>
                        {typeof p.score === "number" && <span>score {p.score.toFixed(2)}</span>}
                        <span>found by {p.found_by.join(" + ")}</span>
                      </div>
                      <p className="mt-2 text-sm whitespace-pre-line text-slate-700">{p.text}</p>
                    </div>
                  </div>
                </li>
              ))}
            </ol>
          )}
        </Card>
      )}
    </div>
  );
}

function Documents() {
  const { data, error, loading, reload } = useApi<DocumentsResponse>("/api/v1/kb/documents");
  const [category, setCategory] = useState("");
  const docs = useMemo(() => (data?.documents ?? []).filter((d) => !category || d.category === category), [data, category]);
  const kb = data?.knowledge_base as
    | { status?: string; chunks?: number; embedding?: { provider?: string; model?: string; dimensions?: number } }
    | undefined;
  return (
    <Card
      title={`Documents${data ? ` (${data.count})` : ""}`}
      actions={
        data && (
          <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label="Filter by category" className="rounded-md border border-slate-300 bg-white px-1.5 py-0.5 text-xs">
            <option value="">All categories</option>
            {Object.keys(data.categories).map((c) => (
              <option key={c} value={c}>
                {CATEGORY_LABEL[c] ?? c} ({data.documents.filter((d) => d.category === c).length})
              </option>
            ))}
          </select>
        )
      }
      bodyClassName="p-0"
    >
      {error ? (
        <div className="p-4"><ErrorNotice error={error} onRetry={reload} /></div>
      ) : loading && !data ? (
        <div className="p-4"><Spinner /></div>
      ) : !docs.length ? (
        <EmptyState icon={<BookOpenText className="size-8" />} title="No documents loaded">
          The backend loads the documents when it starts. Check the status at the top right; if the knowledge base is still
          loading, try again in a minute.
        </EmptyState>
      ) : (
        <>
          {kb && (
            <p className="border-b border-slate-100 px-4 py-2 text-xs text-slate-500">
              {kb.status} · {kb.chunks} passages
              {kb.embedding?.provider && ` · vectors: ${kb.embedding.provider} ${kb.embedding.model ?? ""} (${kb.embedding.dimensions ?? "?"} dimensions)`}
              {data && (
                <span className="mt-1 block">
                  {Object.entries(data.categories).map(([c, text]) => (
                    <span key={c} className="block">{String(text)}</span>
                  ))}
                </span>
              )}
            </p>
          )}
          <ul className="max-h-[75dvh] divide-y divide-slate-100 overflow-y-auto">
            {docs.map((d) => (
              <li key={d.doc_id} className="px-4 py-2.5">
                <a href={d.url} target="_blank" rel="noopener noreferrer" className="text-sm font-medium text-slate-800 hover:text-brand-800 hover:underline">
                  {d.title}
                </a>
                <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                  <span className="font-medium text-slate-600">{d.publisher}</span>
                  <Badge tone={d.category === "communication" ? "violet" : d.category === "interventions" ? "sky" : "brand"}>{CATEGORY_LABEL[d.category] ?? d.category}</Badge>
                  <span>{d.chunks} passages</span>
                  <span>· {d.format}</span>
                </div>
                <p className="mt-0.5 text-xs text-slate-500">{d.license}</p>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}
