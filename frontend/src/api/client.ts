export interface Workspace {
  id: string;
  company_name: string;
  reporting_period: string;
  industry_sector: string;
  revenue_crore: number;
  frameworks: string[];
}

export interface SourceItem {
  id: string;
  title: string;
  source_kind: string;
  evidence_tier: string;
  source_url: string | null;
  robots_allowed: boolean;
  retrieved_at: string;
  extraction_metadata: Record<string, unknown>;
  metrics_count: number;
  chunks_count: number;
  duplicates_filtered: number;
  status: string;
}

export interface QuestionItem {
  id: string;
  question_code: string;
  framework: string;
  category: string;
  prompt: string;
  answer: string | null;
  confidence: number;
  status: string;
  citations: Array<{ ref?: string; formula?: string; factor?: string; tier?: string; snippet?: string }>;
  audit_lineage: Record<string, unknown>;
  approved_by: string | null;
  approved_at: string | null;
}

export interface CalculationLedgerItem {
  id: string;
  metric_name: string;
  scope: string;
  method: string;
  facility: string;
  raw_input_summary: string;
  normalized_activity_value: number;
  normalized_activity_unit: string;
  factor_reference: string;
  formula: string;
  result_value: number;
  result_unit: string;
  citation_ref: string;
}

export interface CalculationsResponse {
  summary: {
    scope_1_tco2e: number;
    scope_2_location_tco2e: number;
    scope_2_market_tco2e: number;
    scope_3_tco2e: number;
    total_market_tco2e: number;
    emission_intensity_tco2e_per_crore: number;
  };
  ledger: CalculationLedgerItem[];
}

export interface ComplianceFindingItem {
  id: string;
  framework: string;
  clause: string;
  requirement: string;
  applicable: boolean;
  materiality: string;
  finding_status: string;
  rationale: string;
  evidence_ref: string | null;
}

export interface ConflictItem {
  id: string;
  metric_key: string;
  conflict_type: string;
  description: string;
  candidate_a: Record<string, unknown>;
  candidate_b: Record<string, unknown>;
  status: string;
  resolution_note: string | null;
  resolved_by: string | null;
}

export interface AgentMetadata {
  name: string;
  display_name: string;
  step_order: number;
  role: string;
  tools: string[];
  input_schema: Record<string, string>;
  output_schema: Record<string, string>;
  max_retries: number;
  last_status: string;
  last_error: string | null;
  logs: string[];
}

export interface AgentRunItem {
  id: string;
  agent_name: string;
  step_order: number;
  status: string;
  tools_used: string[];
  tokens_in: number;
  tokens_out: number;
  latency_ms: number;
  cost_usd: number;
  retries: number;
  error_message: string | null;
  output_payload: Record<string, unknown>;
}

export interface WorkflowItem {
  id: string;
  objective: string;
  status: string;
  current_step: number;
  inject_failure_agent: string | null;
  total_tokens: number;
  total_cost_usd: number;
  error_message: string | null;
  started_at: string;
  completed_at: string | null;
  agent_runs: AgentRunItem[];
}

export interface BenchmarkResult {
  workspace_id: string;
  workflow_id: string;
  question_count: number;
  metrics_extracted: number;
  conflicts_detected: number;
  extraction_accuracy_pct: number;
  auto_fill_accuracy_pct: number;
  evidence_coverage_pct: number;
  validation_pass_rate_pct: number;
  elapsed_seconds: number;
}

export interface BenchmarkJob {
  workflow_id: string;
  status: string;
  error_message: string | null;
  result: BenchmarkResult | null;
}

interface WorkflowStatus {
  workflow_id: string;
  status: string;
  current_step: number;
  error_message: string | null;
}

const delay = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms));

async function waitForWorkflow(wid: string, workflowId: string): Promise<void> {
  const deadline = Date.now() + 10 * 60 * 1000;
  while (Date.now() < deadline) {
    const workflow = await req<WorkflowStatus>(
      `/api/workspaces/${wid}/workflows/${workflowId}/status`
    );
    if (workflow.status === "completed") return;
    if (workflow.status === "failed") {
      throw new Error(workflow.error_message || "The workflow failed.");
    }
    await delay(1500);
  }
  throw new Error("The workflow is taking longer than expected. Refresh to check its status.");
}

export interface ChatCitation {
  ref: string;
  source: string;
  tier: string;
  score: number;
  snippet: string;
}

export interface ChatCard {
  title: string;
  items?: Array<{ label: string; value: string }>;
  columns?: string[];
  rows?: string[][];
  suggestions?: string[];
}

export interface ExtractedMetricItem {
  id: string;
  metric_key: string;
  raw_label: string;
  value: number;
  unit: string;
  normalized_value: number;
  normalized_unit: string;
  reporting_year: string;
  facility: string;
  boundary: string;
  data_quality: string;
  page_or_cell_ref: string;
  confidence: number;
}

export interface ChatMessageItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: ChatCitation[];
  agents_used: string[];
  cards: ChatCard[];
  created_at: string;
}

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => req<{ status: string; gemini_configured: boolean; registered_agents: number; db_dialect: string }>("/api/health"),
  listWorkspaces: () => req<Workspace[]>("/api/workspaces"),
  createWorkspace: (body: Partial<Workspace>) =>
    req<{ id: string }>("/api/workspaces", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  seedSampleBundle: (wid: string, questionCount = 300) =>
    req<{ added_sources: number; added_questions: number }>(`/api/workspaces/${wid}/seed-sample-bundle?question_count=${questionCount}`, { method: "POST" }),
  runBenchmark: (wid: string, questionCount = 300) =>
    req<BenchmarkResult>(`/api/workspaces/${wid}/benchmark?question_count=${questionCount}`, { method: "POST" }),
  uploadFile: async (wid: string, file: File, evidenceTier = "primary", isQuestionnaire = false) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("evidence_tier", evidenceTier);
    fd.append("is_questionnaire", String(isQuestionnaire));
    return req<{ kind: string; filename: string }>(`/api/workspaces/${wid}/upload`, { method: "POST", body: fd });
  },
  scrapeUrl: (wid: string, url: string, maxPages = 2) =>
    req<Record<string, unknown>>(`/api/workspaces/${wid}/scrape`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url, max_pages: maxPages }),
    }),
  listSources: (wid: string) => req<SourceItem[]>(`/api/workspaces/${wid}/sources`),
  listMetrics: (wid: string) => req<ExtractedMetricItem[]>(`/api/workspaces/${wid}/metrics`),
  listQuestionnaire: (wid: string, params: { framework?: string; status?: string; search?: string; limit?: number; offset?: number }) => {
    const qs = new URLSearchParams();
    if (params.framework) qs.set("framework", params.framework);
    if (params.status) qs.set("status", params.status);
    if (params.search) qs.set("search", params.search);
    qs.set("limit", String(params.limit ?? 150));
    qs.set("offset", String(params.offset ?? 0));
    return req<{ total: number; summary: Record<string, number>; items: QuestionItem[] }>(`/api/workspaces/${wid}/questionnaire?${qs.toString()}`);
  },
  approveQuestion: (wid: string, qid: string, reviewer = "ESG Lead", answer?: string) =>
    req<{ id: string; status: string }>(`/api/workspaces/${wid}/questionnaire/${qid}/approve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reviewer, answer }),
    }),
  getCalculations: (wid: string) => req<CalculationsResponse>(`/api/workspaces/${wid}/calculations`),
  simulateCalc: (activity_value: number, unit: string, factor_key: string, version: string) =>
    req<{ normalized_activity: number; normalized_unit: string; result_tco2e: number; factor_value: number; factor_version: string }>(
      "/api/calculations/simulate",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ activity_value, unit, factor_key, version }),
      }
    ),
  getCompliance: (wid: string) =>
    req<{ summary: Record<string, number>; findings: ComplianceFindingItem[] }>(`/api/workspaces/${wid}/compliance`),
  listConflicts: (wid: string) => req<ConflictItem[]>(`/api/workspaces/${wid}/conflicts`),
  resolveConflict: (cid: string, action: string, note: string) =>
    req<{ id: string; status: string }>(`/api/conflicts/${cid}/resolve`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, note }),
    }),
  ragSearch: (wid: string, query: string, filters: { period?: string; facility?: string; evidence_tier?: string }) =>
    req<Array<Record<string, unknown>>>(`/api/workspaces/${wid}/rag/search`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, top_k: 8, ...filters }),
    }),
  getAgentRegistry: () => req<AgentMetadata[]>("/api/agents/registry"),
  listWorkflows: (wid: string) => req<WorkflowItem[]>(`/api/workspaces/${wid}/workflows`),
  runWorkflow: (wid: string, body: { objective?: string; enable_web_research?: boolean; target_urls?: string[]; inject_failure_agent?: string | null }) =>
    req<{ workflow_id: string; status: string }>(`/api/workspaces/${wid}/workflows/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
  resumeWorkflow: (wfId: string) =>
    req<{ workflow_id: string; status: string; checkpoint_step: number }>(`/api/workflows/${wfId}/resume`, { method: "POST" }),
  waitForWorkflow,
  getReport: (wid: string) => req<{ workspace_id: string; report_markdown: string }>(`/api/workspaces/${wid}/report`),
  getChatHistory: (wid: string) => req<ChatMessageItem[]>(`/api/workspaces/${wid}/chat`),
  sendChatMessage: (wid: string, message: string) =>
    req<ChatMessageItem>(`/api/workspaces/${wid}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    }),
  clearChatHistory: (wid: string) => req<{ status: string }>(`/api/workspaces/${wid}/chat`, { method: "DELETE" }),
  extractPending: (wid: string) => req<{ indexed_count: number }>(`/api/workspaces/${wid}/extract-pending`, { method: "POST" }),
  deleteSource: (wid: string, sid: string) => req<{ status: string }>(`/api/workspaces/${wid}/sources/${sid}`, { method: "DELETE" }),
  resetWorkspace: (wid: string) => req<{ status: string }>(`/api/workspaces/${wid}/reset`, { method: "POST" }),
  deleteWorkspace: (wid: string) => req<{ status: string }>(`/api/workspaces/${wid}`, { method: "DELETE" }),
  reindexWorkspace: (wid: string) => req<{ workflow_id: string; status: string }>(`/api/workspaces/${wid}/reindex`, { method: "POST" }),
  loadStandardQuestions: (wid: string) => req<{ questions_added: number; workflow_id: string }>(`/api/workspaces/${wid}/load-standard-questions`, { method: "POST" }),
  runSandboxBenchmark: (questionCount = 300) =>
    req<{ workspace_id: string; workflow_id: string; status: string }>(`/api/benchmark/sandbox?question_count=${questionCount}`, { method: "POST" }),
  waitForSandboxBenchmark: async (workflowId: string): Promise<BenchmarkResult> => {
    const deadline = Date.now() + 10 * 60 * 1000;
    while (Date.now() < deadline) {
      const job = await req<BenchmarkJob>(`/api/benchmark/sandbox/${workflowId}`);
      if (job.status === "completed") {
        if (!job.result) throw new Error("Benchmark completed without returning its results.");
        return job.result;
      }
      if (job.status === "failed") {
        throw new Error(job.error_message || "The sandbox benchmark failed.");
      }
      await delay(1500);
    }
    throw new Error("The benchmark is taking longer than expected. Refresh to check its status.");
  },
};
