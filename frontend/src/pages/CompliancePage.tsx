import { ComplianceFindingItem } from "../api/client";

interface Props {
  summary: Record<string, number>;
  findings: ComplianceFindingItem[];
}

export default function CompliancePage({ summary, findings }: Props) {
  const statusPill = (st: string) => {
    if (st === "Compliant") return "bg-[#B8F36B]/15 text-[#B8F36B]";
    if (st === "Missing Disclosure") return "bg-amber-400/20 text-amber-300";
    if (st === "Non-Compliance") return "bg-rose-500/20 text-rose-300";
    return "bg-white/10 text-slate-300";
  };

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="glass-card rounded-2xl p-5 border border-[#B8F36B]/30">
          <div className="text-xs text-slate-400">Verified Compliant</div>
          <div className="text-2xl font-bold text-[#B8F36B] mt-1 tabular-nums">{summary["Compliant"] || 0}</div>
        </div>
        <div className="glass-card rounded-2xl p-5 border border-amber-400/30">
          <div className="text-xs text-slate-400">Missing Disclosure (Gap)</div>
          <div className="text-2xl font-bold text-amber-300 mt-1 tabular-nums">{summary["Missing Disclosure"] || 0}</div>
        </div>
        <div className="glass-card rounded-2xl p-5 border border-rose-400/30">
          <div className="text-xs text-slate-400">Non-Compliance Findings</div>
          <div className="text-2xl font-bold text-rose-400 mt-1 tabular-nums">{summary["Non-Compliance"] || 0}</div>
        </div>
        <div className="glass-card rounded-2xl p-5 border border-white/10">
          <div className="text-xs text-slate-400">Not Applicable</div>
          <div className="text-2xl font-bold text-slate-300 mt-1 tabular-nums">{summary["Not Applicable"] || 0}</div>
        </div>
      </div>

      <div className="glass-card rounded-2xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-white/[0.07] font-semibold text-sm text-white">
          Applicability, Materiality &amp; Compliance Matrix
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-white/[0.07] bg-[#0B1020]/50 text-slate-400">
                <th className="py-3 px-4">Framework</th>
                <th className="py-3 px-4">Clause</th>
                <th className="py-3 px-4">Requirement</th>
                <th className="py-3 px-4">Applicable</th>
                <th className="py-3 px-4">Materiality</th>
                <th className="py-3 px-4">Classification</th>
                <th className="py-3 px-4">Rationale &amp; Citation</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {findings.map((f) => (
                <tr key={f.id} className="hover:bg-white/[0.03]">
                  <td className="py-3 px-4"><span className="px-2 py-0.5 rounded bg-[#0B1020]/70 border border-white/10">{f.framework}</span></td>
                  <td className="py-3 px-4 font-semibold text-white">{f.clause}</td>
                  <td className="py-3 px-4 text-slate-200 max-w-xs">{f.requirement}</td>
                  <td className="py-3 px-4">{f.applicable ? "Yes" : "No"}</td>
                  <td className="py-3 px-4">{f.materiality}</td>
                  <td className="py-3 px-4"><span className={`px-2.5 py-0.5 rounded-full font-semibold ${statusPill(f.finding_status)}`}>{f.finding_status}</span></td>
                  <td className="py-3 px-4 text-slate-300 max-w-md">{f.rationale} {f.evidence_ref && f.evidence_ref !== "None" ? `[${f.evidence_ref}]` : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
