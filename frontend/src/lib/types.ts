/**
 * Types shared by the front end.
 *
 * Response bodies come from the backend's OpenAPI document (`api-schema.d.ts`,
 * regenerated with `npm run gen:api`). The model-information response, the health
 * checks and the streaming events are typed by hand here because the OpenAPI
 * document describes them only as plain objects.
 */
import type { components } from "./api-schema";

type S = components["schemas"];

export type AgentResult = S["AgentResult"];
export type AgentAction = S["Action"];
export type Citation = S["Citation"];
export type RiskAssessment = S["RiskAssessment"];
export type Factor = S["Factor"];
export type BarrierDetail = S["BarrierDetail"];
export type Persona = S["Persona"];
export type TalkingPoint = S["TalkingPoint"];
export type Validation = S["Validation"];
export type GeneratedFile = S["GeneratedFile"];
export type Profile = S["Profile"];
export type PredictResponse = S["PredictResponse"];
export type PredictionRecord = S["PredictionRecord"];
export type OutreachPlan = S["OutreachPlan"];
export type FollowupTask = S["FollowupTask"];
export type AgentRunSummary = S["AgentRunSummary"];
export type Conversation = S["Conversation"];
export type KBDocument = S["KBDocument"];
export type DocumentsResponse = S["DocumentsResponse"];
export type QAResponse = S["QAResponse"];
export type SearchResponse = S["SearchResponse"];
export type SearchPassage = S["Passage"];
export type ErrorResponse = S["ErrorResponse"];
export type BatchResponse = S["BatchResponse"];
export type BatchResult = S["BatchResult"];
export type BatchPrediction = S["BatchPrediction"];

/** Questionnaire answers keyed by question name (`/model/info` features). */
export type Answers = Record<string, number | string>;

// --- /health ------------------------------------------------------------------------

export interface Capability {
  available: boolean;
  reason?: string | null;
  method?: string | null;
}

export type CapabilityName = "prediction" | "knowledge_search" | "qa" | "agent";

export interface HealthCheck {
  status: string;
  [key: string]: unknown;
}

export interface Health {
  status: "ok" | "degraded";
  version: string;
  checks: Record<string, HealthCheck>;
  capabilities: Record<CapabilityName, Capability>;
}

// --- /model/info --------------------------------------------------------------------

export interface FeatureValue {
  value: number | string;
  label: string;
}

export interface FeatureSpec {
  name: string;
  question: string;
  type: "ordinal" | "binary" | "category" | "ordinal_category" | string;
  values: FeatureValue[];
  rank: number;
  importance: number;
  explanation_group: string;
  actionable: boolean;
  barrier_code: string | null;
  /** Always ask it: a blank makes the estimate less certain. */
  key_question?: boolean;
}

export interface BarrierCode {
  code: string;
  label: string;
  description: string;
  question: string | null;
  kb_categories: string[];
  is_fallback: boolean;
}

export interface PersonaInfo {
  id: number;
  name: string;
  description: string;
  outreach_tone: string;
  primary_barrier: string;
  train_share: number;
  train_seasonal_vaccine_rate: number;
}

export interface ThresholdMetrics {
  threshold: number;
  accuracy: number;
  precision: number;
  recall: number;
  f1: number;
  specificity: number;
  precision_unvaccinated: number;
  recall_unvaccinated: number;
  flagged_share: number;
  false_flag_rate: number;
}

export interface TierMetrics {
  n: number;
  share: number;
  observed_vaccination_rate: number;
  mean_predicted: number;
}

export interface SplitMetrics {
  roc_auc: number;
  roc_auc_sd?: number;
  pr_auc: number;
  brier: number;
  ece: number;
  at_threshold: ThresholdMetrics;
  tiers: Record<string, TierMetrics>;
}

export interface ModelInfo {
  model_version: string;
  trained_at: string;
  algorithm: string;
  target: string;
  positive_class: string;
  training_data: { source: string; rows: number; positive_rate: number; sha256?: string };
  metrics: { cv: SplitMetrics; test: SplitMetrics };
  decision: {
    threshold: number;
    tiers: { high_below: number; low_from: number };
    labels: Record<string, string>;
    cost_ratio_missed_vs_unneeded_contact?: number;
  };
  explanations: { method: string; unit: string };
  input_rules: {
    n_questions: number;
    all_fields_optional: boolean;
    requires_one_of: string[];
    low_completeness_below: number;
    key_questions?: string[];
    persona_min_opinion_answers: number;
  };
  features: FeatureSpec[];
  barrier_codes: BarrierCode[];
  personas: PersonaInfo[];
  warnings: Record<string, string>;
  library_versions: Record<string, string>;
  limitations: string[];
  disclaimer: string;
}

// --- streaming events of POST /api/v1/agent/chat ----------------------------------------

interface EventBase {
  t_ms: number;
}

export interface StartEvent extends EventBase {
  type: "start";
  run_id: string;
  session_id: string;
}

export interface StepEvent extends EventBase {
  type: "step";
  node: string;
  label: string;
  plan?: Record<string, unknown>;
  validation?: Validation;
  problems?: string[];
  fallback?: boolean;
  status?: string;
  prediction?: boolean;
}

export interface ToolCallEvent extends EventBase {
  type: "tool_call";
  node?: string;
  id: string;
  name: string;
  args: Record<string, unknown>;
}

export interface RetrievedPassage {
  n: number;
  chunk_id: string;
  title: string;
  score?: number | null;
}

export interface ToolResultEvent extends EventBase {
  type: "tool_result";
  node?: string;
  id: string;
  name: string;
  ok: boolean;
  summary?: string;
  ms?: number;
  error?: string;
  passages?: RetrievedPassage[];
  /** On a successful predict_vaccination result: the prediction, shaped as in the final result. */
  risk_assessment?: RiskAssessment | null;
  barriers?: BarrierDetail[];
}

export interface ErrorEvent extends EventBase {
  type: "error";
  code: string;
  message: string;
  fatal?: boolean;
}

export interface TokenEvent extends EventBase {
  type: "token";
  text: string;
}

export interface FinalEvent extends EventBase {
  type: "final";
  result: AgentResult;
}

/** Stored traces also hold the model calls (not streamed). */
export interface LlmCallEvent extends EventBase {
  type: "llm_call";
  node: string;
  ms: number;
}

export type AgentEvent =
  | StartEvent
  | StepEvent
  | ToolCallEvent
  | ToolResultEvent
  | ErrorEvent
  | TokenEvent
  | FinalEvent
  | LlmCallEvent;

/** GET /api/v1/agent/runs/{id}: the stored run. */
export interface StoredRun {
  id: string;
  created_at: string;
  session_id: string;
  status: string;
  intent: string;
  request: { message: string; profile_id?: string | null; questionnaire?: Answers | null };
  plan?: Record<string, unknown> | null;
  trace: AgentEvent[];
  final: AgentResult | null;
  duration_ms: number;
  llm_calls: number;
  tool_calls: number;
  fallbacks: string[];
}
