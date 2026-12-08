import { useEffect, useState } from "react";
import { Upload, Globe, FileText, FileSpreadsheet, Trash2, Loader2, Table2 } from "lucide-react";
import { api, ExtractedMetricItem, SourceItem } from "../api/client";

interface Props {
  workspaceId: string;
  sources: SourceItem[];
  onRefresh: () => Promise<void>;
}

function formatMeta(meta: Record<string, unknown>): string {
  if (!meta || Object.keys(meta).length === 0) return "Ready";
  const parts: string[] = [];
  if (meta.total_pages) parts.push(`${meta.total_pages} pages`);
  if (meta.sheets_total) parts.push(`${meta.sheets_total} sheets`);
  if (Array.isArray(meta.hidden_sheets) && meta.hidden_sheets.length > 0) parts.push(`${meta.hidden_sheets.length} hidden`);
  if (meta.formulas_detected) parts.push(`${meta.formulas_detected} formulas`);
  if (meta.tables) parts.push(`${meta.tables} tables`);
  if (meta.ocr_confidence) parts.push(`OCR ${Math.round(Number(meta.ocr_confidence) * 100)}%`);
  if (meta.pages_visited) parts.push(`${meta.pages_visited} web pages`);
  return parts.join(" · ") || "Indexed";
}

export default function DocumentsPage({ workspaceId, sources, onRefresh }: Props) {
  const [scrapeUrl, setScrapeUrl] = useState("");
  const [msg, setMsg] = useState<{ text: string; isError?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [uploadingName, setUploadingName] = useState("");
  const [metrics, setMetrics] = useState<ExtractedMetricItem[]>([]);

  const loadMetrics = async () => {
    try {
      const m = await api.listMetrics(workspaceId);
      setMetrics(m);
    } catch {
      setMetrics([]);
    }
  };

  useEffect(() => {
    void loadMetrics();
  }, [workspaceId, sources.length]);

  const handleUploadDoc = async (e: React.ChangeEvent<HTMLInputElement>, isQuestionnaire: boolean) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setBusy(true);
    setUploadingName(file.name);
    setMsg(null);
    try {
      const res = await api.uploadFile(workspaceId, file, "primary", isQuestionnaire);
      setMsg({ text: `Processed "${res.filename}" cleanly! Metrics table & AI Chat updated.` });
      await onRefresh();
      await loadMetrics();
    } catch (err) {
      setMsg({ text: String(err), isError: true });
    } finally {
      setBusy(false);
      setUploadingName("");
    }
  };

  const handleScrape = async () => {
    if (!scrapeUrl.trim()) return;
    setBusy(true);
    setMsg(null);
    try {
      const res = await api.scrapeUrl(workspaceId, scrapeUrl.trim(), 2);
      setMsg({ text: `Scraped ${String(res.url)} (robots.txt allowed: ${String(res.robots_allowed)}).` });
      setScrapeUrl("");
      await onRefresh();
    } catch (err) {
      setMsg({ text: String(err), isError: true });
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async (sid: string) => {
    setBusy(true);
    try {
      await api.deleteSource(workspaceId, sid);
      await onRefresh();
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      {busy && uploadingName && (
        <div className="p-4 rounded-xl bg-[#20D9C0]/10 border border-[#20D9C0]/40 flex items-center gap-3 text-xs text-white">
          <Loader2 className="w-4 h-4 text-[#20D9C0] animate-spin shrink-0" />
          <span>Uploading &amp; extracting ESG tables, OCR, and metrics from <strong>{uploadingName}</strong>...</span>
        </div>
      )}

      {msg && (
        <div
          className={`p-3.5 rounded-xl border text-xs font-medium ${
            msg.isError
              ? "bg-rose-500/15 border-rose-400/30 text-rose-200"
              : "bg-[#20D9C0]/15 border-[#20D9C0]/30 text-[#20D9C0]"
          }`}
        >
          {msg.text}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        <div className="glass-card rounded-2xl p-5 flex flex-col justify-between space-y-4">
          <div className="space-y-1.5">
            <div className="w-9 h-9 rounded-xl bg-[#20D9C0]/15 text-[#20D9C0] flex items-center justify-center">
              <Upload className="w-4 h-4" />
            </div>
            <h3 className="font-bold text-sm text-white">Upload ESG Report</h3>
            <p className="text-xs text-slate-400">PDF, Excel (merged/hidden/formulas), Word, or Scanned Invoice.</p>
          </div>
          <label className="w-full text-center py-2.5 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow cursor-pointer hover:brightness-110">
            {busy ? "Processing..." : "Choose Document"}
            <input type="file" accept=".pdf,.xlsx,.xlsm,.docx,.png,.jpg,.jpeg,.txt" className="hidden" onChange={(e) => void handleUploadDoc(e, false)} disabled={busy} />
          </label>
        </div>

        <div className="glass-card rounded-2xl p-5 flex flex-col justify-between space-y-4">
          <div className="space-y-1.5">
            <div className="w-9 h-9 rounded-xl bg-[#B8F36B]/15 text-[#B8F36B] flex items-center justify-center">
              <FileSpreadsheet className="w-4 h-4" />
            </div>
            <h3 className="font-bold text-sm text-white">Import Questionnaire</h3>
            <p className="text-xs text-slate-400">Upload any 300–1,000 question CSV or XLSX survey.</p>
          </div>
          <label className="w-full text-center py-2.5 rounded-xl bg-[#B8F36B]/15 border border-[#B8F36B]/30 text-[#B8F36B] text-xs font-bold cursor-pointer hover:bg-[#B8F36B]/25">
            {busy ? "Importing..." : "Choose CSV / XLSX"}
            <input type="file" accept=".csv,.xlsx,.xlsm" className="hidden" onChange={(e) => void handleUploadDoc(e, true)} disabled={busy} />
          </label>
        </div>

        <div className="glass-card rounded-2xl p-5 flex flex-col justify-between space-y-4">
          <div className="space-y-1.5">
            <div className="w-9 h-9 rounded-xl bg-[#9275FF]/20 text-[#9275FF] flex items-center justify-center">
              <Globe className="w-4 h-4" />
            </div>
            <h3 className="font-bold text-sm text-white">Scrape Web URL</h3>
            <p className="text-xs text-slate-400">JS-rendered sustainability portal (respects robots.txt).</p>
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              value={scrapeUrl}
              onChange={(e) => setScrapeUrl(e.target.value)}
              placeholder="https://company.com/esg"
              className="flex-1 min-w-0 px-3 py-2 rounded-xl bg-[#0B1020]/80 border border-white/10 text-xs text-white"
            />
            <button onClick={() => void handleScrape()} disabled={busy || !scrapeUrl.trim()} className="px-3.5 py-2 rounded-xl bg-[#9275FF] text-white text-xs font-semibold shrink-0 disabled:opacity-40">
              Scrape
            </button>
          </div>
        </div>
      </div>

      <div className="glass-card rounded-2xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-white/[0.07] font-semibold text-sm text-white flex items-center gap-2">
          <FileText className="w-4 h-4 text-[#20D9C0]" /> Uploaded Sources ({sources.length})
        </div>
        {sources.length === 0 ? (
          <div className="p-6 text-xs text-slate-400">No documents uploaded yet. Upload your first ESG PDF, Excel, or Word document above.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-white/[0.07] bg-[#0B1020]/40 text-slate-400">
                  <th className="py-3 px-5">Document / URL</th>
                  <th className="py-3 px-4">Type</th>
                  <th className="py-3 px-4">Details</th>
                  <th className="py-3 px-4">Metrics</th>
                  <th className="py-3 px-4">Chunks</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4 text-right">Remove</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06]">
                {sources.map((s) => (
                  <tr key={s.id} className="hover:bg-white/[0.03]">
                    <td className="py-3 px-5 font-medium text-white max-w-xs truncate">{s.title}</td>
                    <td className="py-3 px-4 text-slate-300">{s.source_kind}</td>
                    <td className="py-3 px-4 text-slate-400">{formatMeta(s.extraction_metadata)}</td>
                    <td className="py-3 px-4 tabular-nums">{s.metrics_count}</td>
                    <td className="py-3 px-4 tabular-nums">{s.chunks_count}</td>
                    <td className="py-3 px-4">
                      <span className="px-2.5 py-0.5 rounded-full font-semibold bg-[#B8F36B]/15 text-[#B8F36B]">{s.status}</span>
                    </td>
                    <td className="py-3 px-4 text-right">
                      <button onClick={() => void handleDelete(s.id)} title="Delete source" className="p-1.5 rounded-lg text-slate-400 hover:text-rose-400 hover:bg-white/[0.05]">
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Exact Extracted Metrics Table */}
      {metrics.length > 0 && (
        <div className="glass-card rounded-2xl overflow-hidden">
          <div className="px-5 py-3.5 border-b border-white/[0.07] font-semibold text-sm text-white flex items-center gap-2">
            <Table2 className="w-4 h-4 text-[#B8F36B]" /> Exact Extracted ESG Metrics ({metrics.length})
          </div>
          <div className="overflow-x-auto max-h-96 overflow-y-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-white/[0.07] bg-[#0B1020]/50 text-slate-400 sticky top-0">
                  <th className="py-2.5 px-4">Metric Key</th>
                  <th className="py-2.5 px-4">Exact Value</th>
                  <th className="py-2.5 px-4">Normalized</th>
                  <th className="py-2.5 px-4">Context Label</th>
                  <th className="py-2.5 px-4">Period / Facility</th>
                  <th className="py-2.5 px-4">Citation</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.06]">
                {metrics.map((m) => (
                  <tr key={m.id} className="hover:bg-white/[0.03]">
                    <td className="py-2.5 px-4 font-semibold text-white">{m.metric_key.replace(/_/g, " ")}</td>
                    <td className="py-2.5 px-4 text-[#20D9C0] font-semibold tabular-nums whitespace-nowrap">{m.value} {m.unit}</td>
                    <td className="py-2.5 px-4 text-[#B8F36B] tabular-nums whitespace-nowrap">{m.normalized_value} {m.normalized_unit}</td>
                    <td className="py-2.5 px-4 text-slate-300 max-w-xs truncate">{m.raw_label}</td>
                    <td className="py-2.5 px-4 text-slate-400 whitespace-nowrap">{m.reporting_year} · {m.facility}</td>
                    <td className="py-2.5 px-4 font-mono text-slate-400">{m.page_or_cell_ref}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
