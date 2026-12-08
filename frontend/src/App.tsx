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

  return (
    <div className="min-h-screen w-full flex flex-col">
      {/* Unified Chatbot Top Header — Zero Clunky Sidebars */}
      <header className="h-14 border-b border-white/[0.08] bg-[#121C32]/85 backdrop-blur-xl px-4 sm:px-6 flex items-center justify-between gap-3 sticky top-0 z-30">
        {/* Brand + Workspace */}
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-[#20D9C0] to-[#9275FF] text-[#0B1020] flex items-center justify-center font-extrabold text-xs cyan-glow shrink-0">
            IE
          </div>
          <span className="font-bold text-sm text-white hidden md:inline shrink-0">Impactree ESG</span>
          {activeWs && (
            <select
              value={activeWs.id}
              onChange={(e) => {
                const found = workspaces.find((w) => w.id === e.target.value);
                if (found) {
                  setActiveWs(found);
                  void refreshWorkspaceData(found.id);
                }
              }}
              className="bg-[#172640] border border-white/10 rounded-xl px-2.5 py-1 text-xs text-slate-200 max-w-[160px] truncate"
            >
              {workspaces.map((w) => (
                <option key={w.id} value={w.id}>
                  {w.company_name}
                </option>
              ))}
            </select>
          )}
          <button
            onClick={() => void handleCreateWorkspace()}
            title="New Workspace"
            className="p-1.5 rounded-lg bg-[#172640] border border-white/10 text-slate-300 hover:text-white"
          >
            <Plus className="w-3.5 h-3.5" />
          </button>
          <button
            onClick={() => void handleResetWorkspace()}
            title="Clear current workspace data"
            className="p-1.5 rounded-lg bg-[#172640] border border-white/10 text-slate-300 hover:text-rose-300"
          >
            <RotateCcw className="w-3.5 h-3.5" />
          </button>
          {workspaces.length > 1 && (
            <button
              onClick={() => void handleDeleteWorkspace()}
              title="Delete current workspace"
              className="px-2 py-1 rounded-lg bg-[#172640] border border-white/10 text-xs text-slate-400 hover:text-rose-300"
            >
              Del
            </button>
          )}
        </div>

        {/* Center Segmented Pills Inside Chatbot Interface */}
        <nav className="flex items-center gap-1 bg-[#0B1020]/70 p-1 rounded-xl border border-white/[0.08] overflow-x-auto">
          {TOP_TABS.map((t) => {
            const Icon = t.icon;
            const active = tab === t.id;
            return (
              <button
                key={t.id}
                onClick={() => setTab(t.id)}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium whitespace-nowrap transition-all ${
                  active
                    ? "bg-[#20D9C0] text-[#0B1020] font-bold"
                    : "text-slate-300 hover:text-white hover:bg-white/[0.05]"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{t.label}</span>
                {t.id === "math" && openConflicts > 0 && (
                  <span className={`px-1.5 rounded-full text-xs ${active ? "bg-[#0B1020]/20 text-[#0B1020]" : "bg-rose-500/20 text-rose-300"}`}>
                    {openConflicts}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {/* Right Quick Upload CTA */}
        <label className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow cursor-pointer hover:brightness-110 shrink-0 ${uploadingFile ? "opacity-80 pointer-events-none" : ""}`}>
          <Upload className={`w-3.5 h-3.5 ${uploadingFile ? "animate-bounce" : ""}`} />
          <span className="hidden sm:inline">{uploadingFile ? "Uploading..." : "Upload Report"}</span>
          <input type="file" accept=".pdf,.xlsx,.xlsm,.docx,.png,.jpg,.jpeg,.txt,.csv" className="hidden" disabled={Boolean(uploadingFile)} onChange={(e) => void handleTopUpload(e)} />
        </label>
      </header>

      {/* Main Centered Container */}
      <main className="flex-1 p-4 sm:p-6 overflow-y-auto">
        <div className="max-w-5xl mx-auto">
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
                    <div className="p-4 rounded-xl bg-[#B8F36B]/10 border border-[#B8F36B]/30 text-xs text-[#B8F36B] flex flex-wrap gap-4">
                      <span><strong>Isolated Sandbox Score:</strong></span>
                      <span>Extraction: <strong>{sandboxBench.extraction_accuracy_pct}%</strong></span>
                      <span>Auto-Fill: <strong>{sandboxBench.auto_fill_accuracy_pct}%</strong></span>
                      <span>Evidence Coverage: <strong>{sandboxBench.evidence_coverage_pct}%</strong></span>
                      <span>Validation Pass: <strong>{sandboxBench.validation_pass_rate_pct}%</strong></span>
                    </div>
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
  );
}
