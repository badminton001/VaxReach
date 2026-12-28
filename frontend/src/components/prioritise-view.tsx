"use client";

import { AlertTriangle, ArrowRight, Download, FileUp, ListOrdered, RefreshCw, Users } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { PredictionView } from "@/components/prediction-card";
import { useHealth, useReference } from "@/components/providers";
import { Badge, Button, EmptyState, ErrorNotice, Notice, PageHeader, Spinner, TIER_TONE, Tabs } from "@/components/ui";
import type { AttachedResident } from "@/components/workbench/state";
import { api, toApiError, type ApiError } from "@/lib/api";
import { TIER_HINT, TIER_LABEL, cn, percent } from "@/lib/format";
import { handOff } from "@/lib/handoff";
import type { Answers, BatchPrediction, BatchResponse, BatchResult, FeatureSpec, ModelInfo } from "@/lib/types";

const MAX_ROWS = 200;
const TIERS = ["high_priority", "medium_priority", "low_priority"] as const;
type TierFilter = "all" | (typeof TIERS)[number];

/** One resident of the work list: where it came from and what to attach in the workbench. */
interface Row {
  id: string;
  label: string;
  answers: Answers;
  resident: AttachedResident;
}

const WARNING_SHORT: Record<string, string> = {
  key_question_unanswered: "Key question blank",
  low_completeness: "Few answers",
  persona_unavailable: "No persona",
};

// --- CSV -------------------------------------------------------------------------------

/** Minimal RFC 4180 reader: commas, quoted fields, doubled quotes, CRLF or LF. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quoted) {
      if (ch === '"' && text[i + 1] === '"') {
        field += '"';
        i++;
      } else if (ch === '"') quoted = false;
      else field += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") {
      row.push(field);
      field = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(field);
      if (row.some((f) => f.trim() !== "")) rows.push(row);
      row = [];
      field = "";
    } else field += ch;
  }
  row.push(field);
  if (row.some((f) => f.trim() !== "")) rows.push(row);
  return rows;
}

const ID_COLUMNS = ["id", "resident_id", "respondent_id", "resident"];

/** CSV rows to questionnaires. Columns named like the model's questions are read; values
 * of numeric questions are turned into numbers; other columns are ignored and reported.
 * Validation itself is the backend's (the same rules as POST /api/v1/predict). */
function rowsFromCsv(text: string, features: FeatureSpec[]): { rows: Row[]; ignored: string[]; tooMany: boolean } {
  const table = parseCsv(text.replace(/^﻿/, ""));
  if (table.length < 2) return { rows: [], ignored: [], tooMany: false };
  const header = table[0].map((h) => h.trim());
  const byName = new Map(features.map((f) => [f.name, f]));
  const idCol = header.findIndex((h) => ID_COLUMNS.includes(h.toLowerCase()));
  const ignored = header.filter((h, i) => i !== idCol && !byName.has(h) && h !== "");
  const body = table.slice(1);
  const rows = body.slice(0, MAX_ROWS).map((cells, n) => {
    const answers: Answers = {};
    header.forEach((h, i) => {
      const f = byName.get(h);
      const raw = (cells[i] ?? "").trim();
      if (!f || raw === "") return;
      const numeric = f.values.length > 0 && typeof f.values[0].value === "number";
      answers[h] = numeric && /^-?\d+(\.\d+)?$/.test(raw) ? Number(raw) : raw;
    });
    const id = (idCol >= 0 ? cells[idCol]?.trim() : "") || `row ${n + 2}`;
    return { id, label: id, answers, resident: { kind: "questionnaire", answers, answered: Object.keys(answers).length } as AttachedResident };
  });
  return { rows, ignored, tooMany: body.length > MAX_ROWS };
}

/** The work-list score as the workbench's prediction card shows it (no record: not saved). */
function scoredView(p: BatchPrediction, modelVersion: string | null, row: Row): PredictionView | null {
  const x = p.explanation;
  if (!x) return null;
  return {
    probability: p.probability,
    label: p.label,
    risk_tier: p.risk_tier,
    threshold: x.threshold,
    persona: x.persona ?? null,
    input_completeness: p.input_completeness,
    warnings: p.warnings ?? [],
    top_factors: x.top_factors,
    barrier_details: x.barrier_details,
    model_version: modelVersion,
    prediction_id: null,
    profile_id: row.resident.kind === "profile" ? row.resident.id : null,
    note: "Scored on the Prioritise page; not saved",
  };
}

function templateCsv(features: FeatureSpec[]): string {
  return ["id", ...[...features].sort((a, b) => a.rank - b.rank).map((f) => f.name)].join(",") + "\n";
}

// --- page ------------------------------------------------------------------------------

export function PrioritiseView() {
  const { profiles, modelInfo, error: refError, loading: refLoading, reload } = useReference();
  const { capability } = useHealth();
  const prediction = capability("prediction");
  const router = useRouter();
  const [source, setSource] = useState<"samples" | "csv">("samples");
  const [csvRows, setCsvRows] = useState<Row[] | null>(null);
  const [csvNote, setCsvNote] = useState<string | null>(null);
  const [results, setResults] = useState<Map<string, BatchResult> | null>(null);
  const [modelVersion, setModelVersion] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [filter, setFilter] = useState<TierFilter>("all");
  const fileInput = useRef<HTMLInputElement>(null);

  const sampleRows = useMemo<Row[]>(
    () =>
      (profiles ?? []).map((p) => ({
        id: p.id,
        label: `${p.id} · ${p.summary}`,
        answers: p.answers as Answers,
        resident: { kind: "profile", id: p.id, name: p.name, summary: p.summary },
      })),
    [profiles],
  );
  const rows = useMemo(() => (source === "samples" ? sampleRows : (csvRows ?? [])), [source, sampleRows, csvRows]);

  const score = useCallback(async (list: Row[]) => {
    if (!list.length) return;
    setBusy(true);
    setError(null);
    try {
      // With the explanations, "Plan outreach" can open the workbench with the score shown.
      const body = await api.post<BatchResponse>("/api/v1/predict/batch", {
        items: list.map((r) => ({ id: r.id, answers: r.answers })),
        include_explanations: true,
      });
      setModelVersion(body.model_version);
      setResults(new Map(body.items.map((item) => [item.id, item])));
    } catch (e) {
      setError(toApiError(e));
    } finally {
      setBusy(false);
    }
  }, []);

  // Score the sample residents as soon as they are loaded (free: no language model).
  const autoScored = useRef(false);
  useEffect(() => {
    if (source !== "samples" || autoScored.current || !sampleRows.length || !prediction.available) return;
    autoScored.current = true;
    const t = setTimeout(() => void score(sampleRows), 0);
    return () => clearTimeout(t);
  }, [source, sampleRows, prediction.available, score]);

  const ranked = useMemo(() => {
    const out: { row: Row; result: BatchResult }[] = [];
    for (const row of rows) {
      const result = results?.get(row.id);
      if (result) out.push({ row, result });
    }
    const scored = out.filter((x) => x.result.ok && x.result.prediction);
    scored.sort((a, b) => a.result.prediction!.probability - b.result.prediction!.probability);
    return { scored, failed: out.filter((x) => !x.result.ok) };
  }, [rows, results]);

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const x of ranked.scored) c[x.result.prediction!.risk_tier] = (c[x.result.prediction!.risk_tier] ?? 0) + 1;
    return c;
  }, [ranked]);
  const shown = filter === "all" ? ranked.scored : ranked.scored.filter((x) => x.result.prediction!.risk_tier === filter);

  const planOutreach = (row: Row) => {
    const scored = results?.get(row.id)?.prediction;
    handOff(row.resident, scored ? scoredView(scored, modelVersion, row) : null);
    router.push("/");
  };

  const onFile = async (file: File) => {
    if (!modelInfo) return;
    const { rows: parsed, ignored, tooMany } = rowsFromCsv(await file.text(), modelInfo.features);
    const notes = [];
    if (!parsed.length) notes.push("The file has no data rows under a header row.");
    if (tooMany) notes.push(`Only the first ${MAX_ROWS} rows are scored.`);
    if (ignored.length) notes.push(`Columns ignored (not model questions): ${ignored.join(", ")}.`);
    setCsvNote(notes.join(" ") || null);
    setCsvRows(parsed);
    setResults(null);
    if (parsed.length) void score(parsed);
  };

  return (
    <div className="mx-auto max-w-6xl p-4 sm:p-6">
      <PageHeader
        title="Prioritise residents"
        description={
          <>
            Every resident is scored by the prediction model and listed from the least to the most likely to get the flu
            vaccine, so outreach starts at the top. Scoring uses no language model and saves nothing; open a resident in the
            workbench to prepare a plan.
          </>
        }
        actions={
          <Button size="sm" onClick={() => void score(rows)} disabled={!rows.length || !prediction.available} loading={busy}>
            <RefreshCw className="size-4" aria-hidden /> Score again
          </Button>
        }
      />

      <Tabs
        label="Residents to rank"
        value={source}
        onChange={(t) => {
          setSource(t as "samples" | "csv");
          setResults(null);
          setFilter("all");
          if (t === "samples" && sampleRows.length && prediction.available) void score(sampleRows);
        }}
        tabs={[
          { id: "samples", label: <><Users className="size-4" aria-hidden /> Sample residents</> },
          { id: "csv", label: <><FileUp className="size-4" aria-hidden /> Upload a CSV</> },
        ]}
      />

      <div className="mt-4 space-y-4">
        {!prediction.available && (
          <Notice tone="warning">
            <span className="font-medium">Prediction is not available.</span> {prediction.reason}
          </Notice>
        )}
        {refError && !profiles && <ErrorNotice error={refError} title="Could not load the residents" onRetry={reload} />}

        {source === "csv" && modelInfo && (
          <CsvPanel
            modelInfo={modelInfo}
            note={csvNote}
            rows={csvRows?.length ?? 0}
            onPick={() => fileInput.current?.click()}
          />
        )}
        <input
          ref={fileInput}
          type="file"
          accept=".csv,text/csv"
          className="hidden"
          aria-label="Questionnaire CSV file"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) void onFile(f);
            e.target.value = "";
          }}
        />

        {error && <ErrorNotice error={error} title="Could not score the residents" onRetry={() => void score(rows)} />}
        {(busy || (refLoading && !profiles)) && <Spinner label={busy ? "Scoring residents…" : "Loading residents…"} />}

        {ranked.scored.length > 0 && (
          <>
            <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Show priority tier">
              {(["all", ...TIERS] as TierFilter[]).map((t) => {
                const n = t === "all" ? ranked.scored.length : (counts[t] ?? 0);
                const on = filter === t;
                return (
                  <button
                    key={t}
                    type="button"
                    aria-pressed={on}
                    onClick={() => setFilter(t)}
                    className={cn(
                      "rounded-full px-3 py-1 text-xs font-medium ring-1 ring-inset transition-colors",
                      on ? "bg-brand-700 text-white ring-brand-700" : "bg-white text-slate-700 ring-slate-300 hover:bg-slate-50",
                    )}
                  >
                    {t === "all" ? "All" : TIER_LABEL[t]} · {n}
                  </button>
                );
              })}
            </div>
            <WorkList items={shown} modelInfo={modelInfo} onPlan={planOutreach} />
          </>
        )}

        {ranked.failed.length > 0 && <FailedRows items={ranked.failed} />}

        {!busy && results === null && source === "csv" && !csvRows?.length && (
          <EmptyState icon={<ListOrdered className="size-6" aria-hidden />} title="No residents yet">
            Upload a CSV with one resident per row to rank them.
          </EmptyState>
        )}
      </div>
    </div>
  );
}

function CsvPanel({ modelInfo, note, rows, onPick }: { modelInfo: ModelInfo; note: string | null; rows: number; onPick: () => void }) {
  const template = useMemo(() => `data:text/csv;charset=utf-8,${encodeURIComponent(templateCsv(modelInfo.features))}`, [modelInfo]);
  return (
    <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-700">
      <p>
        One resident per row; the header names the questions (for example <code className="font-mono text-xs">doctor_recc_seasonal</code>
        ), and an optional <code className="font-mono text-xs">id</code> column names the resident. Leave a cell empty when the
        question was not asked. Each row is checked with the same rules as a single prediction, and at most {MAX_ROWS} rows are
        scored. The file stays in your browser; only the answers are sent for scoring.
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Button variant="primary" size="sm" onClick={onPick}>
          <FileUp className="size-4" aria-hidden /> Choose a CSV file
        </Button>
        <a
          href={template}
          download="vaxreach-questionnaire-template.csv"
          className="inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium text-brand-800 hover:bg-brand-50"
        >
          <Download className="size-3.5" aria-hidden /> Download a template
        </a>
        {rows > 0 && <span className="text-xs text-slate-600">{rows} row(s) read</span>}
      </div>
      {note && <Notice tone="info">{note}</Notice>}
    </div>
  );
}

function WorkList({
  items,
  modelInfo,
  onPlan,
}: {
  items: { row: Row; result: BatchResult }[];
  modelInfo: ModelInfo | null;
  onPlan: (row: Row) => void;
}) {
  const nQuestions = modelInfo?.input_rules.n_questions ?? 26;
  return (
    <div className="relative overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
      <table className="w-full min-w-[46rem] text-left text-sm">
        <caption className="sr-only">Residents ranked from the least to the most likely to get the flu vaccine</caption>
        <thead className="border-b border-slate-200 bg-slate-50 text-xs text-slate-600">
          <tr>
            <th scope="col" className="w-10 px-3 py-2 font-medium">#</th>
            <th scope="col" className="px-3 py-2 font-medium">Resident</th>
            <th scope="col" className="px-3 py-2 font-medium">Chance of vaccinating</th>
            <th scope="col" className="px-3 py-2 font-medium">Priority</th>
            <th scope="col" className="px-3 py-2 font-medium">Main barrier</th>
            <th scope="col" className="px-3 py-2 font-medium">Answered</th>
            <th scope="col" className="px-3 py-2 font-medium">
              <span className="sr-only">Action</span>
            </th>
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {items.map(({ row, result }, i) => {
            const p = result.prediction!;
            const answered = Math.round(p.input_completeness * nQuestions);
            const notes = (p.warnings ?? []).filter((w) => WARNING_SHORT[w]);
            return (
              <tr key={row.id} className="align-top hover:bg-slate-50/60">
                <td className="px-3 py-2.5 text-xs text-slate-500 tabular-nums">{i + 1}</td>
                <td className="px-3 py-2.5">
                  <div className="max-w-[18rem] font-medium text-slate-800">{row.label}</div>
                  {notes.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {notes.map((w) => (
                        <Badge key={w} tone="amber" title={modelInfo?.warnings?.[w]}>
                          <AlertTriangle className="size-3" aria-hidden /> {WARNING_SHORT[w]}
                        </Badge>
                      ))}
                    </div>
                  )}
                </td>
                <td className="px-3 py-2.5">
                  <div className="flex items-center gap-2">
                    <span className="w-10 text-right font-semibold text-slate-900 tabular-nums">{percent(p.probability)}</span>
                    <span className="h-1.5 w-20 rounded-full bg-slate-100" aria-hidden>
                      <span className="block h-full rounded-full bg-brand-600" style={{ width: `${p.probability * 100}%` }} />
                    </span>
                  </div>
                </td>
                <td className="px-3 py-2.5">
                  <Badge tone={TIER_TONE[p.risk_tier]} title={TIER_HINT[p.risk_tier]}>
                    {TIER_LABEL[p.risk_tier] ?? p.risk_tier}
                  </Badge>
                </td>
                <td className="px-3 py-2.5 text-slate-700">
                  {p.primary_barrier ? p.primary_barrier.label : <span className="text-slate-500">–</span>}
                </td>
                <td className="px-3 py-2.5 text-slate-700 tabular-nums">
                  {answered} / {nQuestions}
                </td>
                <td className="px-3 py-2.5 text-right">
                  <Button
                    size="sm"
                    variant="secondary"
                    className="whitespace-nowrap"
                    onClick={() => onPlan(row)}
                    aria-label={`Plan outreach for ${row.id}`}
                  >
                    Plan outreach <ArrowRight className="size-3.5" aria-hidden />
                  </Button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function FailedRows({ items }: { items: { row: Row; result: BatchResult }[] }) {
  return (
    <div className="rounded-lg border border-rose-200 bg-rose-50/50 p-4 text-sm">
      <h2 className="font-semibold text-rose-900">{items.length} row(s) could not be scored</h2>
      <ul className="mt-2 space-y-1.5 text-rose-900">
        {items.map(({ row, result }) => (
          <li key={row.id}>
            <span className="font-medium">{row.id}:</span> {result.error?.message}
            {(result.error?.details?.length ?? 0) > 0 && (
              <span className="text-rose-800">
                {" "}
                ({(result.error!.details as { field?: string | null; message: string }[])
                  .slice(0, 3)
                  .map((d) => `${d.field ? d.field.replace(/^answers\./, "") + ": " : ""}${d.message}`)
                  .join("; ")}
                )
              </span>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
