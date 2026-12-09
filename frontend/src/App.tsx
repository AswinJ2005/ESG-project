import { useCallback, useEffect, useState } from "react";
import {
  MessageSquare,
  LayoutDashboard,
  FileText,
  Calculator,
  Bot,
  Upload,
  RotateCcw,
  Plus,
  ChevronDown,
  Activity,
  ShieldCheck,
} from "lucide-react";
import {
  AgentMetadata,
  api,
  BenchmarkResult,
  CalculationsResponse,
  ComplianceFindingItem,
  ConflictItem,
  SourceItem,
  WorkflowItem,
  Workspace,
} from "./api/client";
import ChatPage from "./pages/ChatPage";
import DashboardPage from "./pages/DashboardPage";
import DocumentsPage from "./pages/DocumentsPage";
import QuestionnairePage from "./pages/QuestionnairePage";
import CalculationsPage from "./pages/CalculationsPage";
import CompliancePage from "./pages/CompliancePage";
import AgentsPage from "./pages/AgentsPage";
import EvidenceConflictsPage from "./pages/EvidenceConflictsPage";
import ReportsPage from "./pages/ReportsPage";

const TOP_TABS = [
  { id: "chat", label: "Chat", icon: MessageSquare },
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "docs", label: "Doc & Questions", icon: FileText },
  { id: "math", label: "Math", icon: Calculator },
  { id: "agents", label: "Agent & Report", icon: Bot },
];

export default function App() {
  const [tab, setTab] = useState("chat");
  const [docsSubTab, setDocsSubTab] = useState<"documents" | "questionnaire">("documents");
  const [mathSubTab, setMathSubTab] = useState<"calculations" | "compliance" | "conflicts">("calculations");
  const [agentSubTab, setAgentSubTab] = useState<"agents" | "reports">("agents");

  const [workspaces, setWorkspaces] = useState<Workspace[]>([]);
  const [activeWs, setActiveWs] = useState<Workspace | null>(null);
  const [sources, setSources] = useState<SourceItem[]>([]);
  const [calcs, setCalcs] = useState<CalculationsResponse | null>(null);
  const [qSummary, setQSummary] = useState<Record<string, number>>({});
  const [conflicts, setConflicts] = useState<ConflictItem[]>([]);
  const [compliance, setCompliance] = useState<{ summary: Record<string, number>; findings: ComplianceFindingItem[] }>({
    summary: {},
    findings: [],
  });
  const [agents, setAgents] = useState<AgentMetadata[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowItem[]>([]);
  const [sandboxBench, setSandboxBench] = useState<BenchmarkResult | null>(null);
  const [busyBench, setBusyBench] = useState(false);
  const [benchmarkError, setBenchmarkError] = useState<string | null>(null);
  const [uploadingFile, setUploadingFile] = useState<string | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadSeq, setUploadSeq] = useState(0);

  const refreshWorkspaceData = useCallback(async (wid: string) => {
    await api.extractPending(wid).catch(() => null);
    const [srcs, calcRes, qRes, confRes, compRes, agRes, wfRes] = await Promise.all([
      api.listSources(wid),
      api.getCalculations(wid),
      api.listQuestionnaire(wid, { limit: 1 }),
      api.listConflicts(wid),
      api.getCompliance(wid),
      api.getAgentRegistry(),
      api.listWorkflows(wid),
    ]);
    setSources(srcs);
    setCalcs(calcRes);
    setQSummary(qRes.summary);
    setConflicts(confRes);
    setCompliance(compRes);
    setAgents(agRes);
    setWorkflows(wfRes);
  }, []);

  const loadWorkspaces = useCallback(async (selectId?: string) => {
    const wsList = await api.listWorkspaces();
    // Hide isolated Benchmark Sandbox from user dropdown unless explicitly selected
    const userWorkspaces = wsList.filter((w) => w.company_name !== "Benchmark Sandbox");
    const list = userWorkspaces.length > 0 ? userWorkspaces : wsList;
    setWorkspaces(list);
    const target = (selectId && list.find((w) => w.id === selectId)) || list[0] || null;
    setActiveWs(target);
    if (target) {
      await refreshWorkspaceData(target.id);
    }
  }, [refreshWorkspaceData]);

  useEffect(() => {
    void loadWorkspaces();
  }, [loadWorkspaces]);

  const handleRefresh = async () => {
    if (activeWs) {
      await refreshWorkspaceData(activeWs.id);
    }
  };

  const handleUploadReport = async (file: File) => {
    if (!activeWs || uploadingFile) return;
    setTab("chat");
    setUploadError(null);
    setUploadingFile(file.name);
    try {
      const isCsv = file.name.toLowerCase().endsWith(".csv");
      await api.uploadFile(activeWs.id, file, "primary", isCsv);
      await api.sendChatMessage(
        activeWs.id,
        `I just uploaded "${file.name}". Please summarize the document and show the exact extracted ESG data table.`
      );
      await handleRefresh();
      setUploadSeq((s) => s + 1);
    } catch (err) {
      setUploadError(`Upload failed for "${file.name}": ${String(err)}`);
    } finally {
      setUploadingFile(null);
    }
  };

  const handleTopUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    await handleUploadReport(file);
  };

  const handleCreateWorkspace = async () => {
    const name = window.prompt("Enter workspace name:", "ESG Document Workspace");
    if (!name || !name.trim()) return;
    const created = await api.createWorkspace({ company_name: name.trim(), reporting_period: "FY 2025-26", industry_sector: "Enterprise" });
    await loadWorkspaces(created.id);
  };

  const handleDeleteWorkspace = async () => {
    if (!activeWs || workspaces.length <= 1) return;
    if (!window.confirm(`Delete workspace "${activeWs.company_name}"?`)) return;
    await api.deleteWorkspace(activeWs.id);
    await loadWorkspaces();
  };

  const handleResetWorkspace = async () => {
    if (!activeWs) return;
    if (!window.confirm(`Clear all uploaded files, metrics, and chat history in "${activeWs.company_name}"?`)) return;
    await api.resetWorkspace(activeWs.id);
    await handleRefresh();
  };

  const handleSandboxBenchmark = async () => {
    setBusyBench(true);
    setBenchmarkError(null);
    setSandboxBench(null);
    try {
      const job = await api.runSandboxBenchmark(300);
      const result = await api.waitForSandboxBenchmark(job.workflow_id);
      setSandboxBench(result);
    } catch (error) {
      setBenchmarkError(String(error));
    } finally {
      setBusyBench(false);
    }
  };

  const openConflicts = conflicts.filter((c) => c.status !== "resolved").length;
  const benchmarkScore = sandboxBench
    ? (
        sandboxBench.extraction_accuracy_pct +
        sandboxBench.auto_fill_accuracy_pct +
        sandboxBench.evidence_coverage_pct +
        sandboxBench.validation_pass_rate_pct
      ) / 4
    : null;

  return (
    <div className="app-shell h-screen w-full overflow-hidden">
      <header className="app-header h-[72px] px-5 lg:px-7 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <div className="brand-mark shrink-0">IE</div>
          <div className="hidden sm:block min-w-0">
            <div className="text-sm font-bold text-white tracking-tight">Impactree ESG</div>
            <div className="text-[10px] uppercase tracking-[0.18em] text-slate-500 font-semibold">Intelligence Platform</div>
          </div>
        </div>

        {activeWs && (
          <div className="workspace-switcher hidden md:flex items-center">
            <div className="w-2 h-2 rounded-full bg-emerald-400 mr-2 shadow-[0_0_10px_rgba(52,211,153,.75)]" />
            <select
              value={activeWs.id}
              onChange={(e) => {
                const found = workspaces.find((w) => w.id === e.target.value);
                if (found) {
                  setActiveWs(found);
                  void refreshWorkspaceData(found.id);
                }
              }}
              aria-label="Current workspace"
            >
              {workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.company_name}
                </option>
              ))}
            </select>
            <ChevronDown className="w-3.5 h-3.5 text-slate-500 pointer-events-none" />
          </div>
        )}

        <div className="flex items-center gap-2">
          <div className="hidden lg:flex items-center gap-2 px-3 py-2 rounded-xl border border-white/[0.07] bg-white/[0.025] text-xs text-slate-400">
            <Activity className="w-3.5 h-3.5 text-emerald-400" />
            <span>{workflows[0]?.status === "running" ? "Workflow active" : "All systems ready"}</span>
          </div>
          <button
            onClick={() => void handleResetWorkspace()}
            title="Clear current workspace data"
            className="icon-button hidden sm:inline-flex"
          >
            <RotateCcw className="w-4 h-4" />
          </button>
          {workspaces.length > 1 && (
            <button
              onClick={() => void handleDeleteWorkspace()}
              title="Delete current workspace"
              className="icon-button hidden sm:inline-flex hover:!text-rose-300"
            >
              Del
            </button>
          )}
          <label className={`upload-button ${uploadingFile ? "pointer-events-none opacity-70" : ""}`}>
            <Upload className={`w-4 h-4 ${uploadingFile ? "animate-bounce" : ""}`} />
            <span className="hidden sm:inline">{uploadingFile ? "Uploading..." : "Upload report"}</span>
            <input type="file" accept=".pdf,.xlsx,.xlsm,.docx,.png,.jpg,.jpeg,.txt,.csv" className="hidden" disabled={Boolean(uploadingFile)} onChange={(e) => void handleTopUpload(e)} />
          </label>
        </div>
      </header>

      <div className="app-body flex min-h-0">
        <aside className="app-sidebar hidden lg:flex flex-col">
          <nav className="sidebar-nav flex-1">
            {TOP_TABS.map((t) => {
              const Icon = t.icon;
              const active = tab === t.id;
              return (
                <button
                  key={t.id}
                  onClick={() => setTab(t.id)}
                  className={`sidebar-item ${active ? "active" : ""}`}
                >
                  <Icon className="w-[17px] h-[17px]" />
                  <span>{t.label}</span>
                  {t.id === "math" && openConflicts > 0 && (
                    <span className="sidebar-count">{openConflicts}</span>
                  )}
                </button>
              );
            })}
          </nav>

          <div className="p-3">
            <button onClick={() => void handleCreateWorkspace()} className="new-workspace-button">
              <Plus className="w-4 h-4" />
              New workspace
            </button>
            <div className="mt-3 px-2 flex items-center gap-2 text-[11px] text-slate-500">
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
              Evidence audit trail active
            </div>
          </div>
        </aside>

        <main className="app-main flex-1 min-w-0 overflow-y-auto">
          <nav className="mobile-nav lg:hidden">
            {TOP_TABS.map((t) => {
              const Icon = t.icon;
              return (
                <button key={t.id} onClick={() => setTab(t.id)} className={tab === t.id ? "active" : ""}>
                  <Icon className="w-4 h-4" />
                  <span>{t.label}</span>
                </button>
              );
            })}
          </nav>

          <div className="mx-auto w-full max-w-[1180px] px-4 py-5 sm:px-6 sm:py-6 lg:px-8">
          {!activeWs ? (
            <div className="glass-card rounded-2xl p-6 text-xs text-slate-300">Connecting to Impactree ESG...</div>
          ) : (
            <>
              {tab === "chat" && (
                <ChatPage
                  workspaceId={activeWs.id}
                  sources={sources}
                  uploadingFile={uploadingFile}
                  uploadError={uploadError}
                  uploadSeq={uploadSeq}
                  onUploadFile={handleUploadReport}
                  onNavigate={setTab}
                  onRefresh={handleRefresh}
                />
              )}

              {tab === "overview" && (
                <DashboardPage
                  workspaceId={activeWs.id}
                  sources={sources}
                  calcs={calcs}
                  qSummary={qSummary}
                  conflicts={conflicts}
                  complianceSummary={compliance.summary}
                  latestWorkflow={workflows[0] || null}
                  onNavigate={setTab}
                  onRefresh={handleRefresh}
                />
              )}

              {tab === "docs" && (
                <div className="space-y-5">
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => setDocsSubTab("documents")}
                      className={`px-4 py-2 rounded-xl text-xs font-semibold ${
                        docsSubTab === "documents" ? "bg-[#20D9C0] text-[#0B1020]" : "glass-card text-slate-300"
                      }`}
                    >
                      Uploaded Documents ({sources.length})
                    </button>
                    <button
                      onClick={() => setDocsSubTab("questionnaire")}
                      className={`px-4 py-2 rounded-xl text-xs font-semibold ${
                        docsSubTab === "questionnaire" ? "bg-[#20D9C0] text-[#0B1020]" : "glass-card text-slate-300"
                      }`}
                    >
                      Questionnaire ({qSummary.total || 0})
                    </button>
                  </div>
                  {docsSubTab === "documents" ? (
                    <DocumentsPage workspaceId={activeWs.id} sources={sources} onRefresh={handleRefresh} />
                  ) : (
                    <QuestionnairePage workspaceId={activeWs.id} onRefresh={handleRefresh} />
                  )}
                </div>
              )}

              {tab === "math" && (
                <div className="space-y-5">
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      onClick={() => setMathSubTab("calculations")}
                      className={`px-4 py-2 rounded-xl text-xs font-semibold ${
                        mathSubTab === "calculations" ? "bg-[#20D9C0] text-[#0B1020]" : "glass-card text-slate-300"
                      }`}
                    >
                      GHG Calculations
                    </button>
                    <button
                      onClick={() => setMathSubTab("compliance")}
                      className={`px-4 py-2 rounded-xl text-xs font-semibold ${
                        mathSubTab === "compliance" ? "bg-[#20D9C0] text-[#0B1020]" : "glass-card text-slate-300"
                      }`}
                    >
                      Compliance Matrix
                    </button>
                    <button
                      onClick={() => setMathSubTab("conflicts")}
                      className={`px-4 py-2 rounded-xl text-xs font-semibold ${
                        mathSubTab === "conflicts" ? "bg-[#20D9C0] text-[#0B1020]" : "glass-card text-slate-300"
                      }`}
                    >
                      Evidence &amp; Conflicts ({openConflicts})
                    </button>
                  </div>
                  {mathSubTab === "calculations" && <CalculationsPage calcs={calcs} />}
                  {mathSubTab === "compliance" && (
                    <CompliancePage summary={compliance.summary} findings={compliance.findings} />
                  )}
                  {mathSubTab === "conflicts" && (
                    <EvidenceConflictsPage workspaceId={activeWs.id} conflicts={conflicts} onRefresh={handleRefresh} />
                  )}
                </div>
              )}

              {tab === "agents" && (
                <div className="space-y-5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => setAgentSubTab("agents")}
                        className={`px-4 py-2 rounded-xl text-xs font-semibold ${
                          agentSubTab === "agents" ? "bg-[#20D9C0] text-[#0B1020]" : "glass-card text-slate-300"
                        }`}
                      >
                        12-Agent Traces &amp; Recovery
                      </button>
                      <button
                        onClick={() => setAgentSubTab("reports")}
                        className={`px-4 py-2 rounded-xl text-xs font-semibold ${
                          agentSubTab === "reports" ? "bg-[#20D9C0] text-[#0B1020]" : "glass-card text-slate-300"
                        }`}
                      >
                        Generated Report &amp; CSV
                      </button>
                    </div>
                    <button
                      onClick={() => void handleSandboxBenchmark()}
                      disabled={busyBench}
                      className="px-3.5 py-2 rounded-xl bg-[#9275FF]/20 border border-[#9275FF]/40 text-[#9275FF] text-xs font-semibold hover:bg-[#9275FF]/30 disabled:opacity-50"
                    >
                      {busyBench ? "Running Sandbox Benchmark..." : "Run Evaluation Benchmark (Isolated Sandbox)"}
                    </button>
                  </div>

                  {sandboxBench && (
                    <section
                      role="status"
                      aria-live="polite"
                      aria-label="Benchmark results"
                      className="p-4 rounded-xl bg-[#B8F36B]/10 border border-[#B8F36B]/30 text-xs text-[#B8F36B] space-y-3"
                    >
                      <div>
                        <p className="uppercase tracking-wider text-[10px] font-semibold text-[#B8F36B]/75">
                          Overall Benchmark Score (equal-weight average)
                        </p>
                        <p className="text-2xl font-bold tabular-nums">{benchmarkScore?.toFixed(2)}%</p>
                      </div>
                      <div className="flex flex-wrap gap-x-5 gap-y-2">
                        <span>Extraction: <strong>{sandboxBench.extraction_accuracy_pct}%</strong></span>
                        <span>Auto-Fill: <strong>{sandboxBench.auto_fill_accuracy_pct}%</strong></span>
                        <span>Evidence Coverage: <strong>{sandboxBench.evidence_coverage_pct}%</strong></span>
                        <span>Validation Pass: <strong>{sandboxBench.validation_pass_rate_pct}%</strong></span>
                      </div>
                    </section>
                  )}
                  {benchmarkError && <p role="alert" className="text-xs text-rose-300">{benchmarkError}</p>}

                  {agentSubTab === "agents" ? (
                    <AgentsPage workspaceId={activeWs.id} agents={agents} workflows={workflows} onRefresh={handleRefresh} />
                  ) : (
                    <ReportsPage workspaceId={activeWs.id} />
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </main>
      </div>
    </div>
  );
}
