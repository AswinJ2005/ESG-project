import { useEffect, useState } from "react";
import { Play, RotateCcw, AlertOctagon } from "lucide-react";
import { AgentMetadata, api, WorkflowItem } from "../api/client";

interface Props {
  workspaceId: string;
  agents: AgentMetadata[];
  workflows: WorkflowItem[];
  onRefresh: () => Promise<void>;
}

export default function AgentsPage({ workspaceId, agents, workflows, onRefresh }: Props) {
  const [injectAgent, setInjectAgent] = useState<string>("");
  const [enableWeb, setEnableWeb] = useState(false);
  const [liveEvents, setLiveEvents] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const latestWf = workflows[0] || null;

  const watchStream = (wfId: string) => {
    const es = new EventSource(`/api/workflows/${wfId}/stream`);
    es.onmessage = (evt) => {
      try {
        const data = JSON.parse(evt.data);
        if (data.type !== "heartbeat") {
          setLiveEvents((prev) => [`[${new Date().toLocaleTimeString()}] ${data.type}: ${data.agent || data.failed_agent || data.workflow_id}`, ...prev.slice(0, 14)]);
          void onRefresh();
        }
        if (data.type === "workflow_completed" || data.type === "workflow_failed") {
          es.close();
          setBusy(false);
        }
      } catch {
        // ignore parse error
      }
    };
    es.onerror = () => {
      es.close();
      setBusy(false);
    };
  };

  useEffect(() => {
    if (latestWf && latestWf.status === "running") {
      const t = setInterval(() => void onRefresh(), 1500);
      return () => clearInterval(t);
    }
  }, [latestWf?.status]);

  const handleRun = async () => {
    setBusy(true);
    setLiveEvents([]);
    try {
      const res = await api.runWorkflow(workspaceId, {
        enable_web_research: enableWeb,
        inject_failure_agent: injectAgent || null,
      });
      watchStream(res.workflow_id);
      setTimeout(() => void onRefresh(), 800);
    } catch (err) {
      setLiveEvents((prev) => [`[${new Date().toLocaleTimeString()}] error: ${String(err)}`, ...prev]);
      setBusy(false);
    }
  };

  const handleResume = async () => {
    if (!latestWf) return;
    setBusy(true);
    try {
      await api.resumeWorkflow(latestWf.id);
      watchStream(latestWf.id);
      setTimeout(() => void onRefresh(), 800);
    } catch (err) {
      setLiveEvents((prev) => [`[${new Date().toLocaleTimeString()}] error: ${String(err)}`, ...prev]);
      setBusy(false);
    }
  };

  const runMap = new Map((latestWf?.agent_runs || []).map((r) => [r.agent_name, r]));

  return (
    <div className="space-y-6">
      {/* Control Bar */}
      <div className="glass-card rounded-2xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="font-bold text-sm text-white flex items-center gap-2">
            <span className="px-2 py-0.5 rounded-full bg-[#9275FF]/20 text-[#9275FF] text-xs">Dynamic 12-Agent Registry</span>
            Execution DAG &amp; Checkpoint Recovery
          </h2>
          <p className="text-xs text-slate-400 mt-1">
            Inspect live agent I/O schemas, token/cost/latency metrics, or inject a failure to test PostgreSQL checkpoint recovery.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5 text-xs">
          <label className="flex items-center gap-1.5 text-slate-300">
            <input type="checkbox" checked={enableWeb} onChange={(e) => setEnableWeb(e.target.checked)} />
            Enable Live Web Search
          </label>
          <select
            value={injectAgent}
            onChange={(e) => setInjectAgent(e.target.value)}
            className="px-3 py-2 rounded-xl bg-[#0B1020]/80 border border-white/10 text-slate-200"
          >
            <option value="">Normal Run (No Failure)</option>
            <option value="document_extraction">Inject Failure at #6 (Doc Extraction)</option>
            <option value="calculation">Inject Failure at #8 (Calculation)</option>
            <option value="esg_mapping">Inject Failure at #9 (ESG Mapping)</option>
          </select>
          <button
            onClick={handleRun}
            disabled={busy}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#20D9C0] text-[#0B1020] font-bold cyan-glow disabled:opacity-60"
          >
            <Play className="w-3.5 h-3.5" /> Run Workflow
          </button>
          {latestWf?.status === "failed" && (
            <button
              onClick={handleResume}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#B8F36B] text-[#0B1020] font-bold"
            >
              <RotateCcw className="w-3.5 h-3.5" /> Resume from Step {latestWf.current_step}
            </button>
          )}
        </div>
      </div>

      {/* Latest Workflow Banner */}
      {latestWf && (
        <div className={`p-4 rounded-2xl border text-xs flex flex-wrap items-center justify-between gap-3 ${
          latestWf.status === "failed"
            ? "border-rose-400/40 bg-rose-500/15 text-rose-200"
            : latestWf.status === "completed"
            ? "border-[#B8F36B]/40 bg-[#B8F36B]/10 text-[#B8F36B]"
            : "border-[#9275FF]/40 bg-[#9275FF]/15 text-slate-200"
        }`}>
          <div className="flex items-center gap-2">
            {latestWf.status === "failed" && <AlertOctagon className="w-4 h-4 shrink-0" />}
            <span>
              <strong>Workflow {latestWf.id.slice(0, 8)}</strong> · Status: <strong className="uppercase">{latestWf.status}</strong> · Checkpoint Step: <strong>{latestWf.current_step}/12</strong>
              {latestWf.error_message ? ` — ${latestWf.error_message}` : ""}
            </span>
          </div>
          <div className="tabular-nums font-semibold">
            Tokens: {latestWf.total_tokens.toLocaleString()} · Cost: ${latestWf.total_cost_usd.toFixed(4)}
          </div>
        </div>
      )}

      {/* 12-Agent Registry & Live Telemetry Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-3">
        {agents.map((a) => {
          const run = runMap.get(a.name);
          const st = run?.status || a.last_status || "idle";
          const badge =
            st === "completed"
              ? "bg-[#20D9C0]/15 text-[#20D9C0]"
              : st === "failed"
              ? "bg-rose-500/20 text-rose-300"
              : st === "running"
              ? "bg-[#9275FF]/25 text-[#9275FF]"
              : "bg-white/10 text-slate-300";

          return (
            <div key={a.name} className="glass-card rounded-2xl p-4 space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-mono text-[#9275FF]">#{String(a.step_order).padStart(2, "0")}</span>
                <span className={`px-2 py-0.5 rounded-full text-xs font-semibold ${badge}`}>{st}</span>
              </div>
              <div>
                <div className="font-semibold text-xs text-white">{a.display_name}</div>
                <div className="text-xs text-slate-400">{a.role}</div>
              </div>
              <div className="flex flex-wrap gap-1">
                {a.tools.slice(0, 3).map((t) => (
                  <span key={t} className="px-1.5 py-0.5 rounded bg-[#0B1020]/70 border border-white/[0.06] text-xs text-slate-300 font-mono">
                    {t}
                  </span>
                ))}
              </div>
              <div className="pt-2 border-t border-white/[0.06] flex justify-between text-xs text-slate-400 tabular-nums">
                <span>{(run?.tokens_in || 0) + (run?.tokens_out || 0)} tok</span>
                <span>{run?.latency_ms ?? 0}ms</span>
                <span>${(run?.cost_usd ?? 0).toFixed(4)}</span>
              </div>
            </div>
          );
        })}
      </div>

      {/* Live SSE Event Log */}
      {liveEvents.length > 0 && (
        <div className="glass-card rounded-2xl p-4 space-y-2">
          <div className="text-xs font-semibold text-[#20D9C0]">Real-Time SSE Execution Stream</div>
          <div className="font-mono text-xs text-slate-300 space-y-1 max-h-40 overflow-y-auto">
            {liveEvents.map((ev, i) => (
              <div key={i}>{ev}</div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
