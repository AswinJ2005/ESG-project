-- ==============================================================================
-- Impactree ESG Sustainability Intelligence Platform — PostgreSQL + pgvector DDL
-- ==============================================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- 1. Reporting Workspaces / Companies
CREATE TABLE IF NOT EXISTS workspaces (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    company_name VARCHAR(255) NOT NULL,
    reporting_period VARCHAR(64) NOT NULL DEFAULT 'FY 2025-26',
    industry_sector VARCHAR(128) NOT NULL DEFAULT 'Manufacturing',
    revenue_crore DOUBLE PRECISION DEFAULT 2300.0,
    frameworks JSONB NOT NULL DEFAULT '["BRSR","GRI","IFRS S2","ESRS"]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Documents & Scraped Web Sources
CREATE TABLE IF NOT EXISTS sources (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    title VARCHAR(512) NOT NULL,
    source_kind VARCHAR(64) NOT NULL,
    evidence_tier VARCHAR(32) NOT NULL DEFAULT 'primary',
    file_path TEXT,
    source_url TEXT,
    robots_allowed BOOLEAN DEFAULT TRUE,
    published_date VARCHAR(64),
    retrieved_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    extraction_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    content_hash VARCHAR(64),
    status VARCHAR(32) NOT NULL DEFAULT 'indexed'
);

-- 3. Hybrid RAG Evidence Chunks (pgvector + tsvector + deduplication)
CREATE TABLE IF NOT EXISTS evidence_chunks (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    source_id VARCHAR(36) NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    content_hash VARCHAR(64) NOT NULL,
    is_duplicate BOOLEAN NOT NULL DEFAULT FALSE,
    duplicate_of_id VARCHAR(36),
    evidence_tier VARCHAR(32) NOT NULL DEFAULT 'primary',
    company VARCHAR(255),
    period VARCHAR(64),
    facility VARCHAR(255),
    page_or_cell_ref VARCHAR(255),
    embedding vector(768),
    search_tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(content, ''))) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chunks_tsv ON evidence_chunks USING GIN (search_tsv);
CREATE INDEX IF NOT EXISTS idx_chunks_filters ON evidence_chunks (workspace_id, period, facility, evidence_tier);
CREATE INDEX IF NOT EXISTS idx_chunks_hash ON evidence_chunks (workspace_id, content_hash);

-- 4. Normalized Extracted ESG Metrics
CREATE TABLE IF NOT EXISTS extracted_metrics (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    source_id VARCHAR(36) NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    metric_key VARCHAR(128) NOT NULL,
    raw_label VARCHAR(255) NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    unit VARCHAR(64) NOT NULL,
    normalized_value DOUBLE PRECISION,
    normalized_unit VARCHAR(64),
    reporting_year VARCHAR(32) NOT NULL,
    facility VARCHAR(255) NOT NULL DEFAULT 'Corporate',
    boundary VARCHAR(128) NOT NULL DEFAULT 'Operational Control',
    data_quality VARCHAR(32) NOT NULL DEFAULT 'actual',
    page_or_cell_ref VARCHAR(255) NOT NULL,
    confidence DOUBLE PRECISION NOT NULL DEFAULT 0.9,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Versioned Emission Factor Registry
CREATE TABLE IF NOT EXISTS emission_factors (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    factor_key VARCHAR(128) NOT NULL,
    scope VARCHAR(32) NOT NULL,
    method VARCHAR(32) DEFAULT 'standard',
    factor_value DOUBLE PRECISION NOT NULL,
    numerator_unit VARCHAR(64) NOT NULL,
    denominator_unit VARCHAR(64) NOT NULL,
    source_name VARCHAR(255) NOT NULL,
    version VARCHAR(64) NOT NULL,
    region VARCHAR(64) NOT NULL DEFAULT 'India',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (factor_key, version, method)
);

-- 6. Deterministic ESG Calculations Ledger
CREATE TABLE IF NOT EXISTS calculations (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    metric_name VARCHAR(255) NOT NULL,
    scope VARCHAR(32) NOT NULL,
    method VARCHAR(32) NOT NULL DEFAULT 'standard',
    facility VARCHAR(255) NOT NULL DEFAULT 'All',
    raw_input_summary TEXT NOT NULL,
    normalized_activity_value DOUBLE PRECISION NOT NULL,
    normalized_activity_unit VARCHAR(64) NOT NULL,
    factor_id VARCHAR(36) REFERENCES emission_factors(id),
    factor_reference VARCHAR(255) NOT NULL,
    formula TEXT NOT NULL,
    result_value DOUBLE PRECISION NOT NULL,
    result_unit VARCHAR(64) NOT NULL DEFAULT 'tCO2e',
    citation_ref VARCHAR(255) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 7. Questionnaires & Auto-Filled Answers with Audit Lineage
CREATE TABLE IF NOT EXISTS questionnaire_items (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    question_code VARCHAR(64) NOT NULL,
    framework VARCHAR(64) NOT NULL,
    category VARCHAR(128) NOT NULL,
    prompt TEXT NOT NULL,
    answer TEXT,
    confidence DOUBLE PRECISION DEFAULT 0.0,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    citations JSONB NOT NULL DEFAULT '[]'::jsonb,
    audit_lineage JSONB NOT NULL DEFAULT '{}'::jsonb,
    approved_by VARCHAR(128),
    approved_at TIMESTAMPTZ
);

-- 8. Detected Data Conflicts (Never Silently Picked)
CREATE TABLE IF NOT EXISTS conflicts (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    metric_key VARCHAR(128) NOT NULL,
    conflict_type VARCHAR(64) NOT NULL,
    description TEXT NOT NULL,
    candidate_a JSONB NOT NULL,
    candidate_b JSONB NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'escalated',
    resolution_note TEXT,
    resolved_by VARCHAR(128),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ
);

-- 9. Compliance Findings (Missing Disclosure vs Non-Compliance)
CREATE TABLE IF NOT EXISTS compliance_findings (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    framework VARCHAR(64) NOT NULL,
    clause VARCHAR(128) NOT NULL,
    requirement TEXT NOT NULL,
    applicable BOOLEAN NOT NULL DEFAULT TRUE,
    materiality VARCHAR(32) NOT NULL DEFAULT 'High',
    finding_status VARCHAR(64) NOT NULL,
    rationale TEXT NOT NULL,
    evidence_ref VARCHAR(255),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 10. Workflows & Checkpoints (Resume After Failure)
CREATE TABLE IF NOT EXISTS workflows (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    objective TEXT NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'queued',
    current_step INTEGER NOT NULL DEFAULT 0,
    inject_failure_agent VARCHAR(64),
    checkpoint_state JSONB NOT NULL DEFAULT '{}'::jsonb,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    total_cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    error_message TEXT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

-- 11. Per-Agent Execution Telemetry & Logs
CREATE TABLE IF NOT EXISTS agent_runs (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workflow_id VARCHAR(36) NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    agent_name VARCHAR(64) NOT NULL,
    step_order INTEGER NOT NULL,
    status VARCHAR(32) NOT NULL,
    input_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    output_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    tools_used JSONB NOT NULL DEFAULT '[]'::jsonb,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    retries INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ
);

-- 12. Conversational ESG Copilot Chat History
CREATE TABLE IF NOT EXISTS chat_messages (
    id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
    workspace_id VARCHAR(36) NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
    role VARCHAR(32) NOT NULL,
    content TEXT NOT NULL,
    citations JSONB NOT NULL DEFAULT '[]'::jsonb,
    agents_used JSONB NOT NULL DEFAULT '[]'::jsonb,
    cards JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
