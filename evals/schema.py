"""Shared paths and CSV columns for creator evaluation workflows."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EVALS_ROOT = ROOT / "evals"
CREATOR_FOLDERS = ("workflows", "tools", "skills", "agents")
CREATOR_KINDS = {
    "workflows": "workflow",
    "tools": "tool",
    "skills": "skill",
    "agents": "agent",
}

DATASET_COLUMNS = (
    "case_id",
    "difficulty",
    "title",
    "preconditions",
    "user_request",
    "expected_behavior",
    "session_id",
)

RESULT_COLUMNS = (
    "run_id",
    "case_id",
    "difficulty",
    "title",
    "creator_kind",
    "session_id",
    "run_status",
    "run_error",
    "run_warnings",
    "case_use",
    "expected_behavior",
    "creator_provider",
    "creator_model",
    "trace_json",
    "judge_provider",
    "judge_model",
    "llm_judge_score",
    "llm_judge_deviations",
    "llm_judge_error",
    "decision_provider",
    "decision_model",
    "decision_score",
    "decision_error",
    "human_evaluation",
    "comments",
    "captured_at",
    "evaluated_at",
    "evaluation_status",
)

JUDGE_PROVIDER = "google"
JUDGE_MODEL = "gemini-3.5-flash-lite"
DECISION_PROVIDER = "google"
DECISION_MODEL = "gemini-decision-1"
SIMULATOR_PROVIDER = "google"
SIMULATOR_MODEL = "gemini-3.5-flash-lite"
