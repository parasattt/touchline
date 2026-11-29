"""Structural and security hygiene tests for GitHub Actions ETL & cron workflows."""

from __future__ import annotations

import re
from typing import Any

import yaml
from touchline.config import REPO_ROOT

WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"
REQUIRED_ETL_WORKFLOWS = (
    "etl-ci.yml",
    "daily-refresh.yml",
    "matchday-refresh.yml",
    "understat-reprobe.yml",
)

_SECRET_LITERAL_RE = re.compile(
    r"(AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z_-]{20,}|ghp_[0-9A-Za-z]{20,})"
)


def _load_workflow(filename: str) -> tuple[str, dict[Any, Any]]:
    path = WORKFLOWS_DIR / filename
    assert path.exists(), f"Missing workflow file: {path}"
    raw = path.read_text(encoding="utf-8")
    parsed = yaml.safe_load(raw)
    assert isinstance(parsed, dict)
    return raw, parsed


def test_all_etl_workflows_are_valid_yaml_and_never_embed_secrets() -> None:
    for wf_name in REQUIRED_ETL_WORKFLOWS:
        raw, parsed = _load_workflow(wf_name)
        assert not _SECRET_LITERAL_RE.search(raw), f"Hardcoded secret found in {wf_name}!"
        assert parsed.get("permissions") == {"contents": "read"}
        assert "concurrency" in parsed
        # PyYAML parses top-level `on:` as boolean True in YAML 1.1
        triggers = parsed.get("on") or parsed.get(True)
        assert isinstance(triggers, dict)
        assert "workflow_dispatch" in triggers

        jobs = parsed.get("jobs")
        assert isinstance(jobs, dict) and jobs
        for job in jobs.values():
            assert isinstance(job.get("timeout-minutes"), int)


def test_scheduled_cron_workflows_enforce_option2_and_contract_validation() -> None:
    for wf_name in ("daily-refresh.yml", "matchday-refresh.yml"):
        raw, parsed = _load_workflow(wf_name)
        triggers = parsed.get("on") or parsed.get(True)
        assert isinstance(triggers, dict)
        assert "schedule" in triggers and len(triggers["schedule"]) >= 1

        job = next(iter(parsed["jobs"].values()))
        env = job.get("env") or {}
        assert env.get("ENABLE_FOTMOB") == "false"
        assert env.get("ENABLE_UNDERSTAT") == "false"
        assert "${{ secrets.LLM_API_KEY }}" in str(env.get("LLM_API_KEY"))
        assert "${{ secrets.FOOTBALL_DATA_ORG_KEY }}" in str(env.get("FOOTBALL_DATA_ORG_KEY"))
        assert "vars.LLM_MODEL" in str(env.get("LLM_MODEL"))
        assert "vars.LLM_MAX_CALLS_PER_RUN" in str(env.get("LLM_MAX_CALLS_PER_RUN"))
        assert "gemini-3.5-flash-lite" in str(env.get("LLM_MODEL"))
        assert "gemini-2.5-flash" not in raw

        # Must run strict pipeline (not --non-strict) and contract validation pytest
        assert "--non-strict" not in raw
        assert "--max-llm-calls" in raw
        assert "touchline.pipeline" in raw
        assert "touchline.predict_pipeline" in raw
        assert "etl/tests/test_contracts.py" in raw
        assert "actions/cache@v4" in raw


def test_understat_weekly_reprobe_keeps_understat_disabled() -> None:
    raw, parsed = _load_workflow("understat-reprobe.yml")
    triggers = parsed.get("on") or parsed.get(True)
    assert isinstance(triggers, dict)
    assert "schedule" in triggers
    job = next(iter(parsed["jobs"].values()))
    env = job.get("env") or {}
    assert env.get("ENABLE_UNDERSTAT") == "false"
    assert env.get("ENABLE_FOTMOB") == "false"
    assert "reprobe()" in raw
