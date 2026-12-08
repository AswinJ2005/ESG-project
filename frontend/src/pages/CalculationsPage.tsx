import { useEffect, useState } from "react";
import { api, CalculationsResponse } from "../api/client";

export default function CalculationsPage({ calcs }: { calcs: CalculationsResponse | null }) {
  const [kwh, setKwh] = useState(11450000);
  const [version, setVersion] = useState("CEA v19.0 (2024)");
  const [sim, setSim] = useState<{ normalized_activity: number; normalized_unit: string; result_tco2e: number } | null>(null);

  useEffect(() => {
    void api.simulateCalc(kwh, "kWh", "grid_electricity", version).then(setSim).catch(() => null);
  }, [kwh, version]);

  return (
    <div className="space-y-6">
      <div className="glass-card rounded-2xl p-4 border border-[#B8F36B]/30 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="font-bold text-sm text-[#B8F36B]">Deterministic Python Calculation Guardrail</div>
          <div className="text-xs text-slate-300">All unit conversions &amp; emission factors execute in audited Python code. Zero LLM-only math.</div>
        </div>
      </div>

      {/* Live Formula Simulator */}
      <div className="glass-card rounded-2xl p-5 grid grid-cols-1 md:grid-cols-4 gap-4 items-end">
        <div>
          <label className="text-xs text-slate-400 block mb-1">Grid Electricity Input (kWh)</label>
          <input
            type="number"
            value={kwh}
            onChange={(e) => setKwh(Number(e.target.value) || 0)}
            className="w-full px-3 py-2 rounded-xl bg-[#0B1020]/80 border border-white/10 text-xs text-white tabular-nums font-semibold"
          />
        </div>
        <div>
          <label className="text-xs text-slate-400 block mb-1">Emission Factor Version</label>
          <select value={version} onChange={(e) => setVersion(e.target.value)} className="w-full px-3 py-2 rounded-xl bg-[#0B1020]/80 border border-white/10 text-xs text-slate-200">
            <option value="CEA v19.0 (2024)">CEA India v19.0 (0.716 tCO2e/MWh)</option>
            <option value="CEA v19.0 Market">CEA Residual Market (0.716 tCO2e/MWh)</option>
          </select>
        </div>
        <div className="p-3 rounded-xl bg-[#0B1020]/70 border border-white/[0.07]">
          <div className="text-xs text-slate-400">Converted Activity</div>
          <div className="text-sm font-bold text-white tabular-nums mt-0.5">
            {sim ? `${sim.normalized_activity.toLocaleString()} ${sim.normalized_unit}` : "—"}
          </div>
        </div>
        <div className="p-3 rounded-xl bg-[#B8F36B]/10 border border-[#B8F36B]/30">
          <div className="text-xs text-[#B8F36B] font-semibold">Deterministic Output</div>
          <div className="text-base font-bold text-white tabular-nums mt-0.5">
            {sim ? `${sim.result_tco2e.toLocaleString()} tCO2e` : "—"}
          </div>
        </div>
      </div>

      {/* Scope Summary */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Scope 1</div>
          <div className="text-xl font-bold text-[#B8F36B] mt-1 tabular-nums">{calcs?.summary.scope_1_tco2e.toLocaleString() ?? 0} tCO2e</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Scope 2 (Location)</div>
          <div className="text-xl font-bold text-white mt-1 tabular-nums">{calcs?.summary.scope_2_location_tco2e.toLocaleString() ?? 0} tCO2e</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Scope 2 (Market)</div>
          <div className="text-xl font-bold text-[#20D9C0] mt-1 tabular-nums">{calcs?.summary.scope_2_market_tco2e.toLocaleString() ?? 0} tCO2e</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Scope 3</div>
          <div className="text-xl font-bold text-[#9275FF] mt-1 tabular-nums">{calcs?.summary.scope_3_tco2e.toLocaleString() ?? 0} tCO2e</div>
        </div>
        <div className="glass-card rounded-2xl p-4">
          <div className="text-xs text-slate-400">Intensity KPI</div>
          <div className="text-xl font-bold text-[#B8F36B] mt-1 tabular-nums">{calcs?.summary.emission_intensity_tco2e_per_crore ?? 0} t/₹Cr</div>
        </div>
      </div>

      {/* Ledger Table */}
      <div className="glass-card rounded-2xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-white/[0.07] font-semibold text-sm text-white">Formula &amp; Emission Factor Audit Ledger</div>
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-white/[0.07] bg-[#0B1020]/50 text-slate-400">
                <th className="py-3 px-4">Metric</th>
                <th className="py-3 px-4">Scope / Method</th>
                <th className="py-3 px-4">Raw Input</th>
                <th className="py-3 px-4">Emission Factor</th>
                <th className="py-3 px-4">Formula</th>
                <th className="py-3 px-4">Result</th>
                <th className="py-3 px-4">Citation</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/[0.06]">
              {(calcs?.ledger || []).map((c) => (
                <tr key={c.id} className="hover:bg-white/[0.03]">
                  <td className="py-3 px-4 font-medium text-white">{c.metric_name}</td>
                  <td className="py-3 px-4 text-slate-300">{c.scope} ({c.method})</td>
                  <td className="py-3 px-4 tabular-nums">{c.raw_input_summary}</td>
                  <td className="py-3 px-4 text-slate-300">{c.factor_reference}</td>
                  <td className="py-3 px-4 font-mono text-[#B8F36B]">{c.formula}</td>
                  <td className="py-3 px-4 font-bold tabular-nums text-white">{c.result_value} {c.result_unit}</td>
                  <td className="py-3 px-4 font-mono text-[#20D9C0]">{c.citation_ref}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
