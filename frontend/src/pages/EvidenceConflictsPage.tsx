import { useState } from "react";
import { Search } from "lucide-react";
import { api, ConflictItem } from "../api/client";

interface Props {
  workspaceId: string;
  conflicts: ConflictItem[];
  onRefresh: () => Promise<void>;
}

export default function EvidenceConflictsPage({ workspaceId, conflicts, onRefresh }: Props) {
  const [query, setQuery] = useState("electricity consumption MWh Scope 2");
  const [period, setPeriod] = useState("ALL");
  const [tier, setTier] = useState("ALL");
  const [hits, setHits] = useState<Array<Record<string, unknown>>>([]);
  const [busy, setBusy] = useState(false);

  const handleSearch = async () => {
    setBusy(true);
    try {
      const res = await api.ragSearch(workspaceId, query, { period, evidence_tier: tier });
      setHits(res);
    } finally {
      setBusy(false);
    }
  };

  const handleResolve = async (cid: string, action: string) => {
    await api.resolveConflict(cid, action, `Reviewer action: ${action}`);
    await onRefresh();
  };

  return (
    <div className="space-y-6">
      {/* Hybrid RAG Search */}
      <div className="glass-card rounded-2xl p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold text-sm text-white">Hybrid RAG Explorer (pgvector Semantic + tsvector Keyword RRF)</h3>
          <span className="px-2.5 py-0.5 rounded-full bg-[#20D9C0]/15 text-[#20D9C0] text-xs font-semibold">Duplicate Evidence Deduplicated</span>
        </div>
        <div className="grid grid-cols-1 md:grid-cols-5 gap-2">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="md:col-span-2 px-3 py-2 rounded-xl bg-[#0B1020]/80 border border-white/10 text-xs text-slate-200"
          />
          <select value={period} onChange={(e) => setPeriod(e.target.value)} className="px-3 py-2 rounded-xl bg-[#0B1020]/80 border border-white/10 text-xs text-slate-200">
            <option value="ALL">All Periods</option>
            <option value="FY 2025-26">FY 2025-26</option>
          </select>
          <select value={tier} onChange={(e) => setTier(e.target.value)} className="px-3 py-2 rounded-xl bg-[#0B1020]/80 border border-white/10 text-xs text-slate-200">
            <option value="ALL">Primary + Secondary</option>
            <option value="primary">Primary Only</option>
            <option value="secondary">Secondary Only</option>
          </select>
          <button onClick={handleSearch} disabled={busy} className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold cyan-glow">
            <Search className="w-3.5 h-3.5" /> {busy ? "Searching..." : "Search Evidence"}
          </button>
        </div>

        {hits.length > 0 && (
          <div className="space-y-2 pt-2">
            {hits.map((h, i) => (
              <div key={i} className="p-3.5 rounded-xl bg-[#0B1020]/70 border border-white/[0.08] text-xs space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono text-[#20D9C0] font-semibold">{String(h.page_or_cell_ref || h.source_title)}</span>
                  <div className="flex items-center gap-2">
                    <span className="px-2 py-0.5 rounded-full bg-[#B8F36B]/15 text-[#B8F36B]">{String(h.evidence_tier)}</span>
                    <span className="text-slate-400 tabular-nums">RRF: {String(h.rrf_score)} · Sem: {String(h.semantic_score)} · KW: {String(h.keyword_score)}</span>
                  </div>
                </div>
                <p className="text-slate-200">{String(h.content).slice(0, 320)}</p>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Conflict Queue */}
      <div className="space-y-4">
        <div>
          <h3 className="font-bold text-sm text-white">Conflict Resolution &amp; Escalation Queue ({conflicts.length})</h3>
          <p className="text-xs text-slate-400">System detects period, boundary, unit, and actual-vs-estimated mismatches and never silently picks one.</p>
        </div>

        {conflicts.length === 0 ? (
          <div className="glass-card rounded-2xl p-6 text-xs text-slate-400">No conflicts detected in this workspace yet.</div>
        ) : (
          conflicts.map((c) => (
            <div key={c.id} className="glass-card rounded-2xl p-5 border border-rose-400/30 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="font-bold text-sm text-white">{c.metric_key} · {c.conflict_type}</div>
                  <div className="text-xs text-slate-300 mt-0.5">{c.description}</div>
                </div>
                <span className={`px-3 py-1 rounded-full text-xs font-semibold ${
                  c.status === "resolved" ? "bg-[#B8F36B]/15 text-[#B8F36B]" : c.status === "evidence_requested" ? "bg-amber-400/20 text-amber-300" : "bg-rose-500/20 text-rose-300"
                }`}>
                  {c.status}
                </span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                <div className="p-4 rounded-xl bg-[#0B1020]/70 border border-white/10 space-y-1">
                  <div className="text-[#B8F36B] font-semibold">Candidate A ({String(c.candidate_a.data_quality || "actual")})</div>
                  <div className="text-xl font-bold text-white tabular-nums">{String(c.candidate_a.value)} {String(c.candidate_a.unit)}</div>
                  <div className="text-slate-400 font-mono">{String(c.candidate_a.ref)} · {String(c.candidate_a.year)}</div>
                </div>
                <div className="p-4 rounded-xl bg-[#0B1020]/70 border border-white/10 space-y-1">
                  <div className="text-[#20D9C0] font-semibold">Candidate B ({String(c.candidate_b.data_quality || "actual")})</div>
                  <div className="text-xl font-bold text-white tabular-nums">{String(c.candidate_b.value)} {String(c.candidate_b.unit)}</div>
                  <div className="text-slate-400 font-mono">{String(c.candidate_b.ref)} · {String(c.candidate_b.year)}</div>
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                <button onClick={() => handleResolve(c.id, "approve_a")} className="px-3.5 py-2 rounded-xl bg-[#20D9C0] text-[#0B1020] text-xs font-bold">
                  Approve Candidate A
                </button>
                <button onClick={() => handleResolve(c.id, "approve_b")} className="px-3.5 py-2 rounded-xl bg-[#0B1020]/80 border border-white/10 text-slate-200 text-xs font-semibold">
                  Approve Candidate B
                </button>
                <button onClick={() => handleResolve(c.id, "request_evidence")} className="px-3.5 py-2 rounded-xl bg-amber-400/15 text-amber-300 text-xs font-semibold">
                  Request Additional Evidence
                </button>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
