import { useEffect, useState } from "react";
import { Download, RefreshCw } from "lucide-react";
import { api } from "../api/client";

export default function ReportsPage({ workspaceId }: { workspaceId: string }) {
  const [markdown, setMarkdown] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    const r = await api.getReport(workspaceId);
    setMarkdown(r.report_markdown);
  };

  useEffect(() => {
    setError(null);
    void load().catch((err) => setError(String(err)));
  }, [workspaceId]);

  const handleGenerate = async () => {
    setBusy(true);
    setError(null);
    try {
      const job = await api.reindexWorkspace(workspaceId);
      await api.waitForWorkflow(workspaceId, job.workflow_id);
      await load();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  };

  const renderLines = (text: string) => {
    const clean = text.replace(/\*\*/g, "").replace(/^#+\s*/gm, "");
    return clean.split("\n").map((raw, i) => {
      const line = raw.trim();
      if (!line) return <div key={i} className="h-2" />;
      if (/^\d+\./.test(line)) {
        return <div key={i} className="text-sm font-bold text-[#20D9C0] pt-2">{line}</div>;
      }
      if (line.startsWith("- ")) {
        return (
          <div key={i} className="flex items-start gap-2 text-xs text-slate-200 pl-2">
            <span className="w-1.5 h-1.5 rounded-full bg-[#B8F36B] mt-1.5 shrink-0" />
            <span>{line.slice(2)}</span>
          </div>
        );
      }
      return <div key={i} className={i === 0 ? "text-base font-bold text-white" : "text-xs text-slate-200"}>{line}</div>;
    });
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
      <div className="lg:col-span-2 glass-card rounded-2xl p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/[0.08] pb-3">
          <div>
            <div className="text-xs text-[#B8F36B] font-semibold uppercase tracking-wide">Generated ESG Assurance Dossier</div>
            <h3 className="text-base font-bold text-white mt-0.5">Citation-Backed Disclosure Summary</h3>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => void handleGenerate()}
              disabled={busy}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#9275FF]/20 border border-[#9275FF]/40 text-[#9275FF] text-xs font-semibold"
            >
              <RefreshCw className="w-3.5 h-3.5" /> {busy ? "Generating..." : "Refresh Report"}
            </button>
            <a
              href={`/api/workspaces/${workspaceId}/export/csv`}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow"
            >
              <Download className="w-3.5 h-3.5" /> Export CSV
            </a>
          </div>
        </div>
        {error && <p role="alert" className="text-xs text-rose-300">{error}</p>}
        {markdown ? (
          <div className="space-y-1">{renderLines(markdown)}</div>
        ) : (
          <div className="py-6 space-y-3">
            <p className="text-xs text-slate-400">No report generated yet for this workspace.</p>
            <button
              onClick={() => void handleGenerate()}
              disabled={busy}
              className="px-4 py-2 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow"
            >
              {busy ? "Generating..." : "Generate Report Now"}
            </button>
          </div>
        )}
      </div>

      <div className="glass-card rounded-2xl p-5 space-y-3 h-fit">
        <h3 className="font-semibold text-sm text-white">Midnight Aurora Design System</h3>
        <div className="space-y-2 text-xs">
          <div className="flex items-center justify-between"><span className="text-slate-300">Midnight Navy BG</span><span className="flex items-center gap-2 font-mono"><span className="w-4 h-4 rounded bg-[#0B1020] border border-white/20" />#0B1020</span></div>
          <div className="flex items-center justify-between"><span className="text-slate-300">Deep Navy Sidebar</span><span className="flex items-center gap-2 font-mono"><span className="w-4 h-4 rounded bg-[#121C32] border border-white/20" />#121C32</span></div>
          <div className="flex items-center justify-between"><span className="text-slate-300">Slate-Blue Cards</span><span className="flex items-center gap-2 font-mono"><span className="w-4 h-4 rounded bg-[#172640] border border-white/20" />#172640</span></div>
          <div className="flex items-center justify-between"><span className="text-slate-300">Electric Cyan CTA</span><span className="flex items-center gap-2 font-mono text-[#20D9C0]"><span className="w-4 h-4 rounded bg-[#20D9C0]" />#20D9C0</span></div>
          <div className="flex items-center justify-between"><span className="text-slate-300">Aurora Purple AI</span><span className="flex items-center gap-2 font-mono text-[#9275FF]"><span className="w-4 h-4 rounded bg-[#9275FF]" />#9275FF</span></div>
          <div className="flex items-center justify-between"><span className="text-slate-300">Neon Lime ESG</span><span className="flex items-center gap-2 font-mono text-[#B8F36B]"><span className="w-4 h-4 rounded bg-[#B8F36B]" />#B8F36B</span></div>
        </div>
      </div>
    </div>
  );
}
