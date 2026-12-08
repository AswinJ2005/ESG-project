import { Cell, Pie, PieChart, ResponsiveContainer, Tooltip, BarChart, Bar, XAxis, YAxis, CartesianGrid } from "recharts";
import { Upload, ShieldCheck, AlertTriangle, BarChart3, MessageSquare } from "lucide-react";
import {
  api,
  CalculationsResponse,
  ConflictItem,
  SourceItem,
  WorkflowItem,
} from "../api/client";

interface Props {
  workspaceId: string;
  sources: SourceItem[];
  calcs: CalculationsResponse | null;
  qSummary: Record<string, number>;
  conflicts: ConflictItem[];
  complianceSummary: Record<string, number>;
  latestWorkflow: WorkflowItem | null;
  onNavigate: (tab: string) => void;
  onRefresh: () => Promise<void>;
}

export default function DashboardPage({
  workspaceId,
  sources,
  calcs,
  qSummary,
  conflicts,
  complianceSummary,
  latestWorkflow,
  onNavigate,
  onRefresh,
}: Props) {
  const s1 = calcs?.summary.scope_1_tco2e ?? 0;
  const s2 = calcs?.summary.scope_2_market_tco2e ?? 0;
  const s3 = calcs?.summary.scope_3_tco2e ?? 0;
  const totalGhg = calcs?.summary.total_market_tco2e ?? 0;

  const handleQuickUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    await api.uploadFile(workspaceId, file, "primary", file.name.toLowerCase().endsWith(".csv"));
    await onRefresh();
    e.target.value = "";
  };

  if (sources.length === 0) {
    return (
      <div className="glass-card rounded-2xl p-10 text-center space-y-4 max-w-2xl mx-auto mt-6">
        <div className="w-14 h-14 rounded-2xl bg-[#20D9C0]/15 text-[#20D9C0] flex items-center justify-center mx-auto cyan-glow">
          <Upload className="w-7 h-7" />
        </div>
        <h2 className="text-lg font-bold text-white">No ESG Reports Uploaded Yet</h2>
        <p className="text-sm text-slate-400">
          This workspace starts completely clean with no default data. Upload any company ESG report (PDF, Excel, Word, Scanned Invoice) or CSV questionnaire to see live metrics, GHG math, and compliance checks.
        </p>
        <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
          <label className="px-5 py-2.5 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow cursor-pointer hover:brightness-110">
            Upload ESG Report
            <input type="file" className="hidden" onChange={(e) => void handleQuickUpload(e)} />
          </label>
          <button
            onClick={() => onNavigate("chat")}
            className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-[#9275FF]/20 border border-[#9275FF]/40 text-[#9275FF] text-xs font-semibold"
          >
            <MessageSquare className="w-3.5 h-3.5" /> Open AI Chat
          </button>
        </div>
      </div>
    );
  }

  const totalMetrics = sources.reduce((acc, s) => acc + s.metrics_count, 0);
  const totalQs = qSummary.total || 0;
  const answeredQs = (qSummary.approved || 0) + (qSummary.auto_filled || 0) + (qSummary.conflict || 0);
  const openConflicts = conflicts.filter((c) => c.status !== "resolved").length;

  const pieData = [
    { name: "Scope 1", value: Math.max(s1, 0.01), color: "#B8F36B" },
    { name: "Scope 2 Market", value: Math.max(s2, 0.01), color: "#20D9C0" },
    { name: "Scope 3", value: Math.max(s3, 0.01), color: "#9275FF" },
  ];

  const barData = [
    { name: "Scope 1", tco2e: s1 },
    { name: "Scope 2 (Loc)", tco2e: calcs?.summary.scope_2_location_tco2e ?? 0 },
    { name: "Scope 2 (Mkt)", tco2e: s2 },
    { name: "Scope 3", tco2e: s3 },
  ];

  return (
    <div className="space-y-5">
      {/* 4 Clean KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Uploaded Sources</div>
          <div className="text-2xl font-bold text-white mt-1 tabular-nums">{sources.length}</div>
          <div className="text-xs text-[#20D9C0] mt-1">{totalMetrics} normalized metrics</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Total GHG (Market)</div>
          <div className="text-2xl font-bold text-[#B8F36B] mt-1 tabular-nums">{totalGhg.toLocaleString()} t</div>
          <div className="text-xs text-slate-400 mt-1">Scope 1 + 2 + 3</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Questionnaire Progress</div>
          <div className="text-2xl font-bold text-white mt-1 tabular-nums">{answeredQs} / {totalQs}</div>
          <div className="text-xs text-[#9275FF] mt-1">{totalQs > 0 ? "Citation-backed answers" : "Upload CSV/XLSX to map"}</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Open Conflicts</div>
          <div className="text-2xl font-bold text-rose-400 mt-1 tabular-nums">{openConflicts}</div>
          <div className="text-xs text-slate-400 mt-1">Workflow: {latestWorkflow?.status || "ready"}</div>
        </div>
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="glass-card rounded-2xl p-5 flex flex-col justify-between">
          <div>
            <h3 className="font-semibold text-sm text-white">Emissions Breakdown</h3>
            <p className="text-xs text-slate-400">{totalGhg.toLocaleString()} tCO2e total</p>
          </div>
          <div className="h-48 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={pieData} dataKey="value" nameKey="name" innerRadius={48} outerRadius={72} paddingAngle={3}>
                  {pieData.map((entry, idx) => (
                    <Cell key={idx} fill={entry.color} />
                  ))}
                </Pie>
                <Tooltip contentStyle={{ backgroundColor: "#121C32", border: "1px solid rgba(255,255,255,0.1)", borderRadius: "12px", fontSize: "12px" }} />
              </PieChart>
            </ResponsiveContainer>
          </div>
          <div className="space-y-1 text-xs">
            <div className="flex justify-between"><span className="text-[#B8F36B]">Scope 1</span><span className="tabular-nums">{s1.toLocaleString()} tCO2e</span></div>
            <div className="flex justify-between"><span className="text-[#20D9C0]">Scope 2 Market</span><span className="tabular-nums">{s2.toLocaleString()} tCO2e</span></div>
            <div className="flex justify-between"><span className="text-[#9275FF]">Scope 3</span><span className="tabular-nums">{s3.toLocaleString()} tCO2e</span></div>
          </div>
        </div>

        <div className="lg:col-span-2 glass-card rounded-2xl p-5 flex flex-col justify-between">
          <div className="flex items-center justify-between mb-2">
            <h3 className="font-semibold text-sm text-white flex items-center gap-2">
              <BarChart3 className="w-4 h-4 text-[#20D9C0]" /> Scope &amp; Method Comparison
            </h3>
            <button onClick={() => onNavigate("math")} className="text-xs text-[#20D9C0] hover:underline">
              Open Math Ledger &rarr;
            </button>
          </div>
          <div className="h-52 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={barData}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(255,255,255,0.07)" />
                <XAxis dataKey="name" stroke="#94A3B8" fontSize={12} />
                <YAxis stroke="#94A3B8" fontSize={12} />
                <Tooltip contentStyle={{ backgroundColor: "#121C32", border: "1px solid rgba(255,255,255,0.1)", borderRadius: "12px", fontSize: "12px" }} />
                <Bar dataKey="tco2e" fill="#20D9C0" radius={[8, 8, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Compliance & Conflicts Quick Summary */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="glass-card rounded-2xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-sm text-white flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-[#B8F36B]" /> Compliance Breakdown
            </h3>
            <button onClick={() => onNavigate("math")} className="text-xs text-[#20D9C0] hover:underline">Details &rarr;</button>
          </div>
          <div className="grid grid-cols-4 gap-2 text-xs">
            <div className="p-2.5 rounded-xl bg-[#0B1020]/60"><div className="text-slate-400">Compliant</div><div className="text-base font-bold text-[#B8F36B]">{complianceSummary["Compliant"] || 0}</div></div>
            <div className="p-2.5 rounded-xl bg-[#0B1020]/60"><div className="text-slate-400">Missing</div><div className="text-base font-bold text-amber-300">{complianceSummary["Missing Disclosure"] || 0}</div></div>
            <div className="p-2.5 rounded-xl bg-[#0B1020]/60"><div className="text-slate-400">Violation</div><div className="text-base font-bold text-rose-400">{complianceSummary["Non-Compliance"] || 0}</div></div>
            <div className="p-2.5 rounded-xl bg-[#0B1020]/60"><div className="text-slate-400">N/A</div><div className="text-base font-bold text-slate-300">{complianceSummary["Not Applicable"] || 0}</div></div>
          </div>
        </div>

        <div className="glass-card rounded-2xl p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="font-semibold text-sm text-white flex items-center gap-2">
              <AlertTriangle className="w-4 h-4 text-rose-400" /> Data Conflicts
            </h3>
            <button onClick={() => onNavigate("math")} className="text-xs text-[#20D9C0] hover:underline">Resolve &rarr;</button>
          </div>
          {conflicts.length === 0 ? (
            <p className="text-xs text-slate-400">Zero conflicts detected across your uploaded files.</p>
          ) : (
            <div className="space-y-2 text-xs">
              {conflicts.slice(0, 2).map((c) => (
                <div key={c.id} className="p-2.5 rounded-xl bg-rose-500/10 border border-rose-400/25 flex justify-between gap-2">
                  <span className="text-slate-200 truncate">{c.description}</span>
                  <span className="text-rose-300 font-semibold shrink-0">{c.status}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
