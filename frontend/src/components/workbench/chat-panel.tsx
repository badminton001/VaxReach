"use client";

import { ArrowUp, ClipboardList, MessageSquarePlus, Paperclip, Square, UserRound, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { useHealth } from "@/components/providers";
import { ResultBody } from "@/components/result-view";
import { ElapsedTimer, TraceTimeline, buildTrace, currentActivity } from "@/components/trace";
import { Button, Disclosure, ErrorNotice, Notice } from "@/components/ui";
import { cn } from "@/lib/format";
import { deserializeError, type AttachedResident, type Turn, type WorkbenchDispatch, type WorkbenchState } from "./state";

export function residentLabel(r: AttachedResident): string {
  return r.kind === "profile" ? `${r.id} · ${r.summary}` : `Questionnaire · ${r.answered} answers`;
}

const PROMPTS_WITH_RESIDENT = [
  "Prepare an outreach plan for this resident and schedule a follow-up call for Nurse Lee next Monday.",
  "How likely is this resident to get vaccinated, and why? Don't save anything.",
  "When should I contact this resident, and what should I say? Save a short plan.",
];
const PROMPTS_WITHOUT = [
  "Can the flu shot give you the flu?",
  "My neighbour says she never gets the flu, so she doesn't need the vaccine. What should I say to her?",
  "Who should not get the nasal spray flu vaccine?",
];

export function ChatPanel({
  state,
  dispatch,
  send,
  stop,
}: {
  state: WorkbenchState;
  dispatch: WorkbenchDispatch;
  send: (message: string) => void;
  stop: () => void;
}) {
  const { capability } = useHealth();
  const agent = capability("agent");
  const [draft, setDraft] = useState("");
  const scroller = useRef<HTMLDivElement>(null);
  const busy = state.turns.some((t) => t.status === "streaming");
  const last = state.turns.at(-1);

  // Keep the newest activity in view while a run streams.
  const lastEvents = last?.events.length ?? 0;
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [state.turns.length, lastEvents, last?.status]);

  const submit = (text: string) => {
    if (!text.trim() || busy || !agent.available) return;
    send(text);
    setDraft("");
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
        <div>
          <h2 className="text-sm font-semibold text-slate-800">2 · Ask the agent</h2>
          <p className="text-xs text-slate-500">
            {state.sessionId ? (
              <>
                Conversation <span className="font-mono">{state.sessionId.slice(0, 18)}</span> · {state.turns.length} message(s)
              </>
            ) : (
              "New conversation"
            )}
          </p>
        </div>
        <Button size="sm" variant="secondary" onClick={() => dispatch({ type: "newConversation" })} disabled={busy || state.turns.length === 0}>
          <MessageSquarePlus className="size-4" aria-hidden /> New conversation
        </Button>
      </div>

      <div ref={scroller} className="min-h-0 flex-1 space-y-4 overflow-y-auto px-4 py-4">
        {state.turns.length === 0 ? (
          <Intro attached={state.attached} onPick={submit} disabled={!agent.available} />
        ) : (
          state.turns.map((t) => (
            <TurnView
              key={t.id}
              turn={t}
              selected={t.id === state.selectedTurnId}
              onSelect={() => dispatch({ type: "select", id: t.id })}
              onCite={(n) => dispatch({ type: "cite", id: t.id, n })}
              onRetry={() => submit(t.message)}
            />
          ))
        )}
      </div>

      <div className="shrink-0 space-y-2 border-t border-slate-100 p-3">
        {state.switchPrompt && (
          <div className="flex flex-wrap items-center gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900" role="status">
            <span className="flex-1">You attached a different resident. Start a new conversation so the earlier messages are not mixed with this resident?</span>
            <Button size="sm" variant="primary" onClick={() => dispatch({ type: "newConversation" })}>
              Start new
            </Button>
            <Button size="sm" variant="ghost" onClick={() => dispatch({ type: "dismissSwitch" })}>
              Keep this one
            </Button>
          </div>
        )}
        <AttachedChip attached={state.attached} onRemove={() => dispatch({ type: "attach", resident: null })} />
        {!agent.available && (
          <Notice tone="warning">
            <span className="font-medium">The agent is not available.</span> {agent.reason}
          </Notice>
        )}
        <form
          className="flex items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            submit(draft);
          }}
        >
          <label htmlFor="chat-input" className="sr-only">
            Message to the agent
          </label>
          <textarea
            id="chat-input"
            rows={2}
            value={draft}
            disabled={!agent.available}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                submit(draft);
              }
            }}
            placeholder={
              agent.available
                ? state.attached
                  ? "Ask about the attached resident, e.g. “Prepare an outreach plan…”"
                  : "Ask a question about flu vaccination, or attach a resident first"
                : "Unavailable"
            }
            className="min-h-11 flex-1 resize-y rounded-md border border-slate-300 bg-white px-3 py-2 text-sm placeholder:text-slate-500 disabled:bg-slate-50"
          />
          {busy ? (
            <Button variant="danger" onClick={stop} aria-label="Stop the run">
              <Square className="size-4" aria-hidden /> Stop
            </Button>
          ) : (
            <Button type="submit" variant="primary" disabled={!draft.trim() || !agent.available} aria-label="Send">
              <ArrowUp className="size-4" aria-hidden /> Send
            </Button>
          )}
        </form>
        <p className="text-xs text-slate-500">
          Enter to send · Shift+Enter for a new line · Runs that save a plan take about 15–30 s. Replies are in English or
          Chinese. Dates: “next Thursday” is the first Thursday after today, “Thursday after next” the one a week later; the
          task shows the date chosen.
        </p>
      </div>
    </div>
  );
}

function AttachedChip({ attached, onRemove }: { attached: AttachedResident | null; onRemove: () => void }) {
  if (!attached) {
    return (
      <div className="flex items-center gap-1.5 rounded-md border border-dashed border-slate-300 px-2.5 py-1.5 text-xs text-slate-500">
        <Paperclip className="size-3.5" aria-hidden />
        No resident attached: the agent can answer general questions. Pick a resident on the left to get a prediction and a plan.
      </div>
    );
  }
  return (
    <div className="flex items-center gap-2 rounded-md border border-brand-200 bg-brand-50 px-2.5 py-1.5 text-xs text-brand-900">
      {attached.kind === "profile" ? <UserRound className="size-3.5" aria-hidden /> : <ClipboardList className="size-3.5" aria-hidden />}
      <span>
        Attached: <span className="font-medium">{residentLabel(attached)}</span>
      </span>
      <button type="button" onClick={onRemove} className="ml-auto rounded p-0.5 hover:bg-brand-100" aria-label="Remove the attached resident">
        <X className="size-3.5" aria-hidden />
      </button>
    </div>
  );
}

function Intro({ attached, onPick, disabled }: { attached: AttachedResident | null; onPick: (s: string) => void; disabled: boolean }) {
  const prompts = attached ? PROMPTS_WITH_RESIDENT : PROMPTS_WITHOUT;
  return (
    <div className="mx-auto max-w-xl py-6">
      <h3 className="text-base font-semibold text-slate-800">How it works</h3>
      <ol className="mt-2 space-y-1.5 text-sm text-slate-600">
        <li>
          <span className="font-medium text-slate-800">1. Attach a resident</span> on the left: a sample resident or a filled-in questionnaire.
        </li>
        <li>
          <span className="font-medium text-slate-800">2. Ask</span> for an outreach plan, an assessment or a fact. The agent predicts, searches the guidance and saves what you ask for.
        </li>
        <li>
          <span className="font-medium text-slate-800">3. Check the result</span> in the result panel (on the right, or below on a narrow screen): the prediction, every cited passage, the saved plan and task, and the checks applied.
        </li>
      </ol>
      <h4 className="mt-5 text-xs font-semibold text-slate-600">
        {attached ? "Try with the attached resident" : "Try a general question"}
      </h4>
      <div className="mt-2 flex flex-col gap-1.5">
        {prompts.map((p) => (
          <button
            key={p}
            type="button"
            disabled={disabled}
            onClick={() => onPick(p)}
            className="rounded-md border border-slate-200 bg-white px-3 py-2 text-left text-sm text-slate-700 hover:border-brand-200 hover:bg-brand-50 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {p}
          </button>
        ))}
      </div>
    </div>
  );
}

function TurnView({
  turn,
  selected,
  onSelect,
  onCite,
  onRetry,
}: {
  turn: Turn;
  selected: boolean;
  onSelect: () => void;
  onCite: (n: number) => void;
  onRetry: () => void;
}) {
  const items = useMemo(() => buildTrace(turn.events), [turn.events]);
  const streaming = turn.status === "streaming";
  return (
    <div className="space-y-2">
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-lg rounded-br-sm bg-brand-700 px-3 py-2 text-sm text-white">
          <p className="whitespace-pre-line">{turn.message}</p>
          {turn.attached && (
            <p className="mt-1 flex items-center gap-1 text-xs text-brand-100">
              <Paperclip className="size-3" aria-hidden /> {residentLabel(turn.attached)}
            </p>
          )}
        </div>
      </div>

      <div
        className={cn(
          "rounded-lg border bg-white p-3 shadow-sm transition-colors",
          selected ? "border-brand-300 ring-1 ring-brand-200" : "border-slate-200",
        )}
        onClick={onSelect}
      >
        {streaming && (
          <div className="sticky -top-4 z-10 -mx-3 -mt-3 mb-3 flex items-center gap-2 rounded-t-lg border-b border-brand-100 bg-white/95 px-3 py-2 text-sm text-brand-800 backdrop-blur" role="status">
            <span className="relative flex size-2.5">
              <span className="absolute inline-flex size-full animate-ping motion-reduce:animate-none rounded-full bg-brand-500 opacity-60" />
              <span className="relative inline-flex size-2.5 rounded-full bg-brand-600" />
            </span>
            <span className="font-medium">Working</span>
            <span className="text-slate-500">
              <ElapsedTimer startedAt={turn.startedAt} />
            </span>
            <span className="truncate text-slate-600">· {currentActivity(items)}</span>
          </div>
        )}

        {streaming && <TraceTimeline items={items} live />}
        {streaming && turn.tokens && <p className="mt-3 text-sm whitespace-pre-line text-slate-700">{turn.tokens}</p>}

        {turn.result && (
          <>
            <ResultBody result={turn.result} onCite={onCite} />
            <Disclosure className="mt-3 border-t border-slate-100 pt-2" summary={`Reasoning trace · ${items.length} steps`}>
              <TraceTimeline items={items} />
            </Disclosure>
          </>
        )}

        {turn.error && (
          <div className="space-y-2">
            {items.length > 0 && (
              <Disclosure summary={`Reasoning trace · ${items.length} steps`} defaultOpen>
                <TraceTimeline items={items} />
              </Disclosure>
            )}
            <ErrorNotice error={deserializeError(turn.error)} title="The request did not complete" onRetry={onRetry} />
          </div>
        )}
        {turn.status === "interrupted" && !turn.result && (
          <Notice tone="warning">This run was interrupted when the page was reloaded. It may have finished on the server; see History.</Notice>
        )}
      </div>
    </div>
  );
}
