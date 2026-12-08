import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

from sqlalchemy.orm import Session

from app.agents.implementations import register_all_12_agents
from app.agents.registry import agent_registry
from app.db.models import AgentRun, Workflow

register_all_12_agents()


class WorkflowEventBus:
    """Broadcasts real-time agent status & trace events to SSE dashboard subscribers."""

    def __init__(self):
        self._queues: dict[str, list[asyncio.Queue]] = {}

    def subscribe(self, workflow_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._queues.setdefault(workflow_id, []).append(q)
        return q

    def unsubscribe(self, workflow_id: str, q: asyncio.Queue) -> None:
        if workflow_id in self._queues and q in self._queues[workflow_id]:
            self._queues[workflow_id].remove(q)

    async def publish(self, workflow_id: str, event: dict[str, Any]) -> None:
        for q in self._queues.get(workflow_id, []):
            await q.put(event)


event_bus = WorkflowEventBus()


async def stream_workflow_events(workflow_id: str) -> AsyncGenerator[str, None]:
    q = event_bus.subscribe(workflow_id)
    try:
        while True:
            try:
                evt = await asyncio.wait_for(q.get(), timeout=15.0)
                yield f"data: {json.dumps(evt)}\n\n"
                if evt.get("type") in ("workflow_completed", "workflow_failed"):
                    break
            except asyncio.TimeoutError:
                yield f"data: {json.dumps({'type': 'heartbeat'})}\n\n"
    finally:
        event_bus.unsubscribe(workflow_id, q)


async def execute_workflow(
    db: Session,
    workflow_id: str,
    resume_from_checkpoint: bool = False,
) -> Workflow:
    """
    Execute the 12-agent DAG with PostgreSQL checkpoint persistence after every step.
    Supports deterministic failure injection and clean resume-from-checkpoint recovery.
    """
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise ValueError(f"Workflow {workflow_id} not found")

    wf.status = "running"
    wf.error_message = None
    db.commit()

    state: dict[str, Any] = dict(wf.checkpoint_state or {})
    state.setdefault("objective", wf.objective)
    start_after_step = wf.current_step if resume_from_checkpoint else 0

    if not resume_from_checkpoint:
        db.query(AgentRun).filter(AgentRun.workflow_id == wf.id).delete()
        wf.total_tokens = 0
        wf.total_cost_usd = 0.0
        wf.current_step = 0
        db.commit()
    else:
        # Clear failure injection flag on recovery resume
        wf.inject_failure_agent = None
        db.commit()

    await event_bus.publish(
        wf.id,
        {
            "type": "workflow_started",
            "workflow_id": wf.id,
            "resumed": resume_from_checkpoint,
            "start_after_step": start_after_step,
        },
    )

    for spec in agent_registry.ordered_agents():
        if resume_from_checkpoint and spec.step_order <= start_after_step:
            # Record skipped_cached trace if not already present as completed
            existing_done = (
                db.query(AgentRun)
                .filter(
                    AgentRun.workflow_id == wf.id,
                    AgentRun.agent_name == spec.name,
                    AgentRun.status == "completed",
                )
                .first()
            )
            if existing_done:
                agent_registry.set_status(spec.name, "completed")
                agent_registry.append_log(spec.name, f"Workflow {wf.id}: skipped (cached checkpoint #{spec.step_order})")
                continue

        run_row = AgentRun(
            workflow_id=wf.id,
            agent_name=spec.name,
            step_order=spec.step_order,
            status="running",
            input_payload={"step_order": spec.step_order, "resumed": resume_from_checkpoint},
            tools_used=spec.tools,
        )
        db.add(run_row)
        db.commit()
        db.refresh(run_row)

        agent_registry.set_status(spec.name, "running")
        await event_bus.publish(
            wf.id,
            {
                "type": "agent_started",
                "agent": spec.name,
                "step_order": spec.step_order,
            },
        )

        retries = 0
        last_exc: Exception | None = None
        result_payload: dict[str, Any] | None = None
        t0 = time.perf_counter()

        while retries <= spec.max_retries:
            try:
                if wf.inject_failure_agent == spec.name:
                    raise RuntimeError(
                        f"Injected failure in '{spec.display_name}' (step {spec.step_order}) for recovery verification."
                    )
                if spec.handler is None:
                    raise RuntimeError(f"Agent '{spec.name}' has no handler.")
                result_payload = await spec.handler(db, wf.workspace_id, state)
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                retries += 1
                agent_registry.append_log(spec.name, f"Retry {retries}/{spec.max_retries}: {exc}")
                # Do not retry injected failure infinitely if caller explicitly injected it
                if wf.inject_failure_agent == spec.name:
                    break

        latency_ms = int((time.perf_counter() - t0) * 1000)

        if last_exc is not None or result_payload is None:
            err_msg = str(last_exc or "Unknown agent failure")
            run_row.status = "failed"
            run_row.retries = retries
            run_row.latency_ms = latency_ms
            run_row.error_message = err_msg
            run_row.completed_at = datetime.now(timezone.utc)

            wf.status = "failed"
            wf.error_message = f"Failed at step {spec.step_order} ({spec.display_name}): {err_msg}"
            db.commit()

            agent_registry.set_status(spec.name, "failed", error=err_msg)
            await event_bus.publish(
                wf.id,
                {
                    "type": "workflow_failed",
                    "workflow_id": wf.id,
                    "failed_agent": spec.name,
                    "step_order": spec.step_order,
                    "error": err_msg,
                    "checkpoint_step": wf.current_step,
                },
            )
            return wf

        # Success: persist checkpoint state immediately
        t_in = int(result_payload.get("tokens_in", 0))
        t_out = int(result_payload.get("tokens_out", 0))
        cost = float(result_payload.get("cost_usd", 0.0))

        run_row.status = "completed"
        run_row.retries = retries
        run_row.latency_ms = latency_ms
        run_row.tokens_in = t_in
        run_row.tokens_out = t_out
        run_row.cost_usd = cost
        run_row.tools_used = result_payload.get("tools_used", spec.tools)
        run_row.output_payload = result_payload.get("output", {})
        run_row.completed_at = datetime.now(timezone.utc)

        state[spec.name] = result_payload.get("output", {})
        wf.current_step = spec.step_order
        wf.checkpoint_state = state
        wf.total_tokens = (wf.total_tokens or 0) + t_in + t_out
        wf.total_cost_usd = round((wf.total_cost_usd or 0.0) + cost, 6)
        db.commit()

        agent_registry.set_status(spec.name, "completed")
        agent_registry.append_log(spec.name, f"Completed step {spec.step_order} in {latency_ms}ms")
        await event_bus.publish(
            wf.id,
            {
                "type": "agent_completed",
                "agent": spec.name,
                "step_order": spec.step_order,
                "latency_ms": latency_ms,
                "tokens": t_in + t_out,
                "cost_usd": cost,
            },
        )

    wf.status = "completed"
    wf.completed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(wf)

    await event_bus.publish(
        wf.id,
        {
            "type": "workflow_completed",
            "workflow_id": wf.id,
            "total_tokens": wf.total_tokens,
            "total_cost_usd": wf.total_cost_usd,
        },
    )
    return wf
