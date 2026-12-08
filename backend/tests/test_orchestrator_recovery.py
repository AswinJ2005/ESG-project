from pathlib import Path

from app.agents.orchestrator import execute_workflow
from app.agents.registry import agent_registry
from app.db.models import AgentRun, Source, Workflow
from evaluation.run_benchmark import run_ground_truth_benchmark


def test_12_agents_registered():
    agents = agent_registry.ordered_agents()
    assert len(agents) == 12
    names = [a.name for a in agents]
    assert names == [
        "orchestrator",
        "planner",
        "research",
        "web_search",
        "web_scraping",
        "document_extraction",
        "rag",
        "calculation",
        "esg_mapping",
        "compliance",
        "verification",
        "report_generation",
    ]


async def test_failure_injection_and_checkpoint_resume(db_session, workspace, tmp_path: Path):
    sample_txt = tmp_path / "energy.txt"
    sample_txt.write_text("Chennai Facility grid electricity FY 2025-26: 11,450 MWh\n", encoding="utf-8")

    src = Source(
        workspace_id=workspace.id,
        title="energy.txt",
        source_kind="text",
        evidence_tier="primary",
        file_path=str(sample_txt),
    )
    db_session.add(src)
    db_session.commit()

    wf = Workflow(
        workspace_id=workspace.id,
        objective="Test recovery after failure",
        inject_failure_agent="document_extraction",
        checkpoint_state={"enable_web_research": False, "target_urls": []},
    )
    db_session.add(wf)
    db_session.commit()
    db_session.refresh(wf)

    failed_wf = await execute_workflow(db_session, wf.id, resume_from_checkpoint=False)
    assert failed_wf.status == "failed"
    assert failed_wf.current_step == 5  # Checkpoint saved right before step 6

    resumed_wf = await execute_workflow(db_session, wf.id, resume_from_checkpoint=True)
    assert resumed_wf.status == "completed"
    assert resumed_wf.current_step == 12
    completed_runs = db_session.query(AgentRun).filter(AgentRun.workflow_id == wf.id, AgentRun.status == "completed").count()
    assert completed_runs == 12


async def test_end_to_end_300_question_benchmark(db_session, tmp_path: Path):
    res = await run_ground_truth_benchmark(db_session, question_count=300, bundle_dir=tmp_path / "bench")
    assert res["question_count"] == 300
    assert res["extraction_accuracy_pct"] >= 80.0
    assert res["auto_fill_accuracy_pct"] >= 85.0
    assert res["evidence_coverage_pct"] >= 90.0
    assert res["validation_pass_rate_pct"] == 100.0
