import { useEffect, useState } from "react";
import { api, QuestionItem } from "../api/client";

interface Props {
  workspaceId: string;
  onRefresh: () => Promise<void>;
}

export default function QuestionnairePage({ workspaceId, onRefresh }: Props) {
  const [items, setItems] = useState<QuestionItem[]>([]);
  const [summary, setSummary] = useState<Record<string, number>>({});
  const [total, setTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [framework, setFramework] = useState("ALL");
  const [status, setStatus] = useState("ALL");
  const [selected, setSelected] = useState<QuestionItem | null>(null);
  const [loadingStd, setLoadingStd] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const load = async () => {
    const res = await api.listQuestionnaire(workspaceId, { framework, status, search, limit: 200 });
    setItems(res.items);
    setSummary(res.summary);
    setTotal(res.total);
  };

  const handleLoadStandard = async () => {
    setLoadingStd(true);
    setActionError(null);
    try {
      const job = await api.loadStandardQuestions(workspaceId);
      await api.waitForWorkflow(workspaceId, job.workflow_id);
      await load();
      await onRefresh();
    } catch (error) {
      setActionError(String(error));
    } finally {
      setLoadingStd(false);
    }
  };

  useEffect(() => {
    void load();
  }, [workspaceId, framework, status, search]);

  const handleApprove = async (q: QuestionItem) => {
    await api.approveQuestion(workspaceId, q.id, "ESG Lead");
    await load();
    await onRefresh();
    setSelected({ ...q, status: "approved", approved_by: "ESG Lead" });
  };

  const badge = (st: string) => {
    if (st === "approved") return "bg-[#B8F36B]/15 text-[#B8F36B]";
    if (st === "auto_filled") return "bg-[#20D9C0]/15 text-[#20D9C0]";
    if (st === "conflict") return "bg-rose-500/20 text-rose-300";
    if (st === "missing") return "bg-amber-400/20 text-amber-300";
    return "bg-white/10 text-slate-300";
  };

  const totAll = summary.total || 1;
  const wApp = Math.round(((summary.approved || 0) / totAll) * 100);
  const wAuto = Math.round(((summary.auto_filled || 0) / totAll) * 100);
  const wConf = Math.round(((summary.conflict || 0) / totAll) * 100);
  const wMiss = Math.round(((summary.missing || 0) / totAll) * 100);

  return (
    <div className="space-y-4">
      <div className="glass-card rounded-2xl p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="font-semibold text-white">
            Questionnaire Intelligence ({summary.total || 0} Questions · Showing {items.length} of {total})
          </span>
          <span className="text-slate-300">
            {summary.approved || 0} Approved · {summary.auto_filled || 0} Auto-Filled · {summary.conflict || 0} Conflicts · {summary.missing || 0} Missing
          </span>
        </div>
        <div className="h-2.5 rounded-full bg-[#0B1020] overflow-hidden flex">
          <div className="bg-[#B8F36B] h-full" style={{ width: `${wApp}%` }} />
          <div className="bg-[#20D9C0] h-full" style={{ width: `${wAuto}%` }} />
          <div className="bg-rose-400 h-full" style={{ width: `${wConf}%` }} />
          <div className="bg-amber-400 h-full" style={{ width: `${wMiss}%` }} />
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <div className="flex flex-wrap gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search questions, codes, answers..."
              className="w-72 px-3 py-1.5 rounded-xl bg-[#0B1020]/80 border border-white/10 text-xs text-slate-200"
            />
            <select value={framework} onChange={(e) => setFramework(e.target.value)} className="px-3 py-1.5 rounded-xl bg-[#0B1020]/80 border border-white/10 text-xs text-slate-200">
              <option value="ALL">All Frameworks</option>
              <option value="BRSR">BRSR</option>
              <option value="GRI">GRI</option>
              <option value="IFRS S2">IFRS S2</option>
              <option value="ESRS">ESRS</option>
            </select>
            <select value={status} onChange={(e) => setStatus(e.target.value)} className="px-3 py-1.5 rounded-xl bg-[#0B1020]/80 border border-white/10 text-xs text-slate-200">
              <option value="ALL">All Statuses</option>
              <option value="approved">Approved</option>
              <option value="auto_filled">Auto-Filled</option>
              <option value="conflict">Conflict</option>
              <option value="missing">Missing</option>
              <option value="pending">Pending</option>
            </select>
          </div>
          <span className="text-xs text-[#20D9C0] font-medium">Click any row for Audit Lineage &rarr;</span>
        </div>
      </div>

      <div className="glass-card rounded-2xl overflow-hidden">
        {(summary.total || 0) === 0 ? (
          <div className="p-8 text-center space-y-3">
            <div className="text-sm font-semibold text-white">No Questionnaire Loaded Yet</div>
            <p className="text-xs text-slate-400 max-w-lg mx-auto">
              Upload a 300–1,000 question CSV/XLSX survey in Documents, or auto-generate the standard BRSR / GRI / IFRS S2 / ESRS disclosure checklist and map it from your uploaded ESG report.
            </p>
            <button
              onClick={() => void handleLoadStandard()}
              disabled={loadingStd}
              className="px-4 py-2 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow hover:brightness-110 disabled:opacity-50"
            >
              {loadingStd ? "Mapping Questions..." : "Auto-Fill Standard ESG Checklist (BRSR / GRI / IFRS S2)"}
            </button>
            {actionError && <p role="alert" className="text-xs text-rose-300">{actionError}</p>}
          </div>
        ) : (
        <div className="overflow-x-auto max-h-[600px]">
          <table className="w-full text-left border-collapse text-xs">
            <thead className="sticky top-0 bg-[#121C32] z-10">
              <tr className="border-b border-white/[0.07] text-slate-400">
                <th className="py-3 px-4">Code</th>
                <th className="py-3 px-4">Framework</th>
                <th className="py-3 px-4">Prompt</th>
                <th className="py-3 px-4">Answer</th>
                <th className="py-3 px-4">Citation</th>
                <th className="py-3 px-4">Conf.</th>
                <th className="py-3 px-4">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {items.map((it) => (
                <tr key={it.id} onClick={() => setSelected(it)} className="hover:bg-white/[0.04] cursor-pointer">
                  <td className="py-3 px-4 font-mono font-semibold text-white">{it.question_code}</td>
                  <td className="py-3 px-4"><span className="px-2 py-0.5 rounded bg-[#0B1020]/70 border border-white/10">{it.framework}</span></td>
                  <td className="py-3 px-4 max-w-xs text-slate-200">{it.prompt}</td>
                  <td className="py-3 px-4 max-w-xs text-white truncate">{it.answer || "—"}</td>
                  <td className="py-3 px-4 font-mono text-[#20D9C0] max-w-xs truncate">{it.citations?.[0]?.ref || "None"}</td>
                  <td className="py-3 px-4 tabular-nums">{Math.round((it.confidence || 0) * 100)}%</td>
                  <td className="py-3 px-4"><span className={`px-2.5 py-0.5 rounded-full font-semibold ${badge(it.status)}`}>{it.status}</span></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        )}
      </div>

      {selected && (
        <div className="fixed inset-y-0 right-0 w-full max-w-md bg-[#121C32]/95 backdrop-blur-xl border-l border-white/10 shadow-2xl p-6 flex flex-col justify-between z-50 overflow-y-auto">
          <div className="space-y-4">
            <div className="flex items-center justify-between border-b border-white/[0.08] pb-3">
              <div>
                <div className="text-xs text-[#9275FF] font-semibold">Audit Lineage Drawer</div>
                <h3 className="font-bold text-sm text-white mt-0.5">{selected.question_code} · {selected.framework}</h3>
              </div>
              <button onClick={() => setSelected(null)} className="px-3 py-1 rounded-xl border border-white/10 text-xs text-slate-300">Close</button>
            </div>
            <div className="space-y-3 text-xs">
              <div className="p-3.5 rounded-xl bg-[#0B1020]/70 border border-white/[0.08]">
                <div className="text-slate-400">Question Prompt</div>
                <div className="text-white mt-1 font-medium">{selected.prompt}</div>
              </div>
              <div className="p-3.5 rounded-xl bg-[#0B1020]/70 border border-white/[0.08]">
                <div className="text-slate-400">Auto-Filled Answer</div>
                <div className="text-white mt-1">{selected.answer || "Pending"}</div>
              </div>
              <div className="p-3.5 rounded-xl bg-[#0B1020]/70 border border-white/[0.08]">
                <div className="text-slate-400">Citations &amp; Formula</div>
                <pre className="text-[#20D9C0] font-mono mt-1 whitespace-pre-wrap">{JSON.stringify(selected.citations, null, 2)}</pre>
              </div>
              <div className="p-3.5 rounded-xl bg-[#0B1020]/70 border border-white/[0.08]">
                <div className="text-slate-400">Agent Lineage &amp; Approval</div>
                <pre className="text-[#B8F36B] font-mono mt-1 whitespace-pre-wrap">{JSON.stringify(selected.audit_lineage, null, 2)}</pre>
              </div>
            </div>
          </div>
          <div className="pt-4 border-t border-white/[0.08] flex gap-2 mt-6">
            <button onClick={() => handleApprove(selected)} className="flex-1 py-2.5 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow">
              Approve Disclosure
            </button>
            <button onClick={() => setSelected(null)} className="px-4 py-2.5 rounded-xl border border-white/10 text-xs text-slate-300 font-semibold">
              Close
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
