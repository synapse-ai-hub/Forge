"""Evaluate captured creator runs with direct Google LLM and decision APIs."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.agent.agent import Agent
from evals.decisions_api import (
    DecisionsApiError,
    get_decisions_model,
    request_decisions,
)
from evals.google_llm import GoogleLlmError, generate_google_content
from evals.operation_delay import ModelOperationDelay
from evals.schema import (
    CREATOR_FOLDERS,
    DECISION_PROVIDER,
    EVALS_ROOT,
    JUDGE_MODEL,
    JUDGE_PROVIDER,
    RESULT_COLUMNS,
)


class EvaluationFailure(Exception):
    """An evaluation response was unavailable or did not match its contract."""


def _parse_decision_prompt(prompt: str) -> tuple[str, list[str]]:
    """Split rendered decision instructions from their ordered score criteria.

    Args:
        prompt: Rendered Jinja template for the decision evaluation.

    Returns:
        Instructions and the six ordered score-level descriptions.

    Raises:
        EvaluationFailure: If the criteria block is missing or malformed.
    """
    start_marker = "<score_criteria>"
    end_marker = "</score_criteria>"
    if prompt.count(start_marker) != 1 or prompt.count(end_marker) != 1:
        raise EvaluationFailure("El prompt Jinja de decisión no tiene un bloque de criterios válido.")
    start = prompt.find(start_marker)
    end = prompt.find(end_marker)
    if end < start:
        raise EvaluationFailure("El prompt Jinja de decisión no tiene un bloque de criterios válido.")

    criteria_block = prompt[start + len(start_marker):end]
    criteria: list[str] = []
    for line in criteria_block.splitlines():
        criterion = line.strip()
        if not criterion:
            continue
        label, separator, description = criterion.partition(": ")
        if not separator or label != str(len(criteria)) or not description.strip():
            raise EvaluationFailure(
                "Los criterios del prompt de decisión deben estar numerados de 0 a 5 en orden."
            )
        criteria.append(criterion)
    if len(criteria) != 6:
        raise EvaluationFailure("El prompt Jinja de decisión debe definir seis criterios, de 0 a 5.")

    instructions = (
        prompt[:start].rstrip()
        + "\n\n"
        + prompt[end + len(end_marker):].lstrip()
    ).strip()
    if not instructions:
        raise EvaluationFailure("El prompt Jinja de decisión no contiene instrucciones.")
    return instructions, criteria


def _read_results(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Read captured runs and require the complete results schema.

    Args:
        path: Results CSV for one creator.

    Returns:
        Original header and result rows.

    Raises:
        OSError: If the file cannot be read.
        csv.Error: If the CSV is malformed.
        ValueError: If the file has no header or lacks required columns.
    """
    with path.open("r", encoding="utf-8-sig", newline="") as results_file:
        reader = csv.DictReader(results_file)
        if reader.fieldnames is None:
            raise ValueError(f"{path}: falta la fila de encabezados.")
        missing = set(RESULT_COLUMNS).difference(reader.fieldnames)
        if missing:
            raise ValueError(
                f"{path}: faltan columnas: {', '.join(sorted(missing))}."
            )
        return reader.fieldnames, list(reader)


def _write_results(
    path: Path,
    fieldnames: list[str],
    rows: list[dict[str, str]],
) -> None:
    """Atomically persist judge results while preserving manual fields.

    Args:
        path: Results CSV.
        fieldnames: Existing CSV header.
        rows: Updated rows.

    Raises:
        OSError: If the updated file cannot be written.
        csv.Error: If CSV serialization fails.
    """
    temporary_path = path.with_name(f".{path.name}.tmp")
    try:
        with temporary_path.open("w", encoding="utf-8-sig", newline="") as results_file:
            writer = csv.DictWriter(
                results_file,
                fieldnames=fieldnames,
                extrasaction="raise",
                lineterminator="\n",
            )
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary_path, path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _parse_judge_result(response: Any) -> tuple[str, str]:
    """Validate Google GenAI's JSON and return the judge score and deviations.

    Args:
        response: JSON text returned directly by Google GenAI.

    Returns:
        Score text and JSON-encoded deviations.

    Raises:
        EvaluationFailure: If the provider call failed or its output is invalid.
    """
    if not isinstance(response, str) or not response.strip():
        raise EvaluationFailure("El LLM-juez no devolvió un objeto JSON.")
    try:
        result = json.loads(response)
    except json.JSONDecodeError as exc:
        raise EvaluationFailure(f"El LLM-juez no devolvió JSON válido: {exc}") from exc
    if not isinstance(result, dict):
        raise EvaluationFailure("El LLM-juez no devolvió un objeto JSON.")

    score = result.get("score")
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 5:
        raise EvaluationFailure("El score del LLM-juez debe ser un número entre 0 y 5.")
    deviations = result.get("deviations")
    if not isinstance(deviations, list) or not all(
        isinstance(item, str) for item in deviations
    ):
        raise EvaluationFailure("El LLM-juez debe devolver deviations como lista de textos.")
    return str(score), json.dumps(deviations, ensure_ascii=False)


def _parse_decision_result(response: Any) -> str:
    """Normalize the typed 0-5 score from Gemini Decisions to 0-1.

    Args:
        response: Parsed JSON object returned by the Decisions API.

    Returns:
        Normalized score text, calculated as the typed score divided by five.

    Raises:
        EvaluationFailure: If the response lacks a valid typed score.
    """
    answers = response.get("answers") if isinstance(response, dict) else None
    score_answer = answers.get("score") if isinstance(answers, dict) else None
    score = score_answer.get("score") if isinstance(score_answer, dict) else None
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 5:
        raise EvaluationFailure(
            "La respuesta tipada del modelo de decisión no contiene un score entre 0 y 5."
        )
    return str(score / 5)


async def _evaluate_row(
    agent: Agent,
    row: dict[str, str],
    throttle: ModelOperationDelay,
) -> None:
    """Evaluate one captured run independently with both configured judges.

    Args:
        agent: App Agent used to render evaluator prompts.
        row: One captured creator run with its full database trace.
        throttle: Shared delay between calls that use a model.

    Returns:
        None.
    """
    case_use = row["case_use"]
    expected_behavior = row["expected_behavior"]
    trace_json = row["trace_json"]
    judge_prompt = agent.prompt(
        "evaluate_creator_case",
        case_use=case_use,
        expected_behavior=expected_behavior,
        trace_json=trace_json,
    )

    row["judge_provider"] = JUDGE_PROVIDER
    row["judge_model"] = JUDGE_MODEL
    row["decision_provider"] = DECISION_PROVIDER
    row["decision_model"] = get_decisions_model()
    row["llm_judge_error"] = ""
    row["decision_error"] = ""

    try:
        judge_response = await generate_google_content(
            model=JUDGE_MODEL,
            contents="Evaluá este proceso usando las instrucciones y los tres datos provistos.",
            throttle=throttle,
            timeout_seconds=300.0,
            operation_name=f"LLM-juez {JUDGE_MODEL}",
            system_instruction=judge_prompt,
            temperature=0,
            top_p=0.5,
            json_output=True,
        )
        row["llm_judge_score"], row["llm_judge_deviations"] = _parse_judge_result(
            judge_response
        )
    except (EvaluationFailure, GoogleLlmError, TimeoutError, TypeError, ValueError) as exc:
        row["llm_judge_score"] = ""
        row["llm_judge_deviations"] = ""
        row["llm_judge_error"] = str(exc)

    decision_state = {
        "case_use": case_use,
        "expected_behavior": expected_behavior,
        "trace": trace_json,
    }
    try:
        await throttle.wait()
        decision_prompt = agent.prompt("evaluate_creator_decision")
        decision_instructions, decision_criteria = _parse_decision_prompt(
            decision_prompt
        )
        decision_response = await request_decisions(
            input_text=json.dumps(decision_state, ensure_ascii=False),
            questions={
                "score": {
                    "type": "score",
                    "instructions": decision_instructions,
                    "criteria": decision_criteria,
                }
            },
        )
        row["decision_score"] = _parse_decision_result(decision_response)
    except (
        DecisionsApiError,
        EvaluationFailure,
        FileNotFoundError,
        TypeError,
        ValueError,
    ) as exc:
        row["decision_score"] = ""
        row["decision_error"] = str(exc)

    row["evaluated_at"] = datetime.now().astimezone().isoformat()
    row["evaluation_status"] = (
        "complete"
        if not row["llm_judge_error"] and not row["decision_error"]
        else "partial"
    )


async def evaluate_creator(
    folder: str,
    agent: Agent,
    throttle: ModelOperationDelay,
) -> tuple[int, int, int]:
    """Evaluate unjudged captured runs for one creator.

    Args:
        folder: Plural creator folder name.
        agent: App Agent used to render evaluator prompts.
        throttle: Shared delay between calls that use a model.

    Returns:
        Counts of evaluated, skipped, and incomplete runs.

    Raises:
        OSError: If the results file cannot be read or written.
        csv.Error: If the results CSV is malformed.
        ValueError: If required result columns are absent.
    """
    path = EVALS_ROOT / folder / "results.csv"
    fieldnames, rows = _read_results(path)
    evaluated = 0
    skipped = 0
    incomplete = 0

    for row in rows:
        if (row.get("run_status") or "").strip() == "failed":
            skipped += 1
            print(
                f"OMITIDA: {folder}/{row['case_id']} sesión {row['session_id']}: "
                f"la ejecución del creador falló: {row.get('run_error', '')}".strip(),
                file=sys.stderr,
            )
            continue
        if not (row.get("trace_json") or "").strip():
            skipped += 1
            continue
        if (row.get("llm_judge_score") or "").strip() and (
            row.get("decision_score") or ""
        ).strip():
            skipped += 1
            continue

        await _evaluate_row(agent, row, throttle)
        _write_results(path, fieldnames, rows)
        evaluated += 1
        if row["evaluation_status"] != "complete":
            incomplete += 1
            print(
                f"PARCIAL: {folder}/{row['case_id']} sesión {row['session_id']}: "
                f"{row['llm_judge_error']} {row['decision_error']}".strip(),
                file=sys.stderr,
            )
        else:
            print(
                f"OK: {folder}/{row['case_id']} sesión {row['session_id']} "
                f"(juez {row['llm_judge_score']}; decisión {row['decision_score']})."
            )

    return evaluated, skipped, incomplete


async def _run(creator: str) -> int:
    """Run selected evaluations with the app's real model clients.

    Args:
        creator: One creator folder or ``all``.

    Returns:
        Zero if all attempted runs completed; one if any run was incomplete.
    """
    agent = Agent()
    throttle = ModelOperationDelay()
    folders = CREATOR_FOLDERS if creator == "all" else (creator,)
    total_evaluated = 0
    total_skipped = 0
    total_incomplete = 0

    for folder in folders:
        try:
            evaluated, skipped, incomplete = await evaluate_creator(
                folder, agent, throttle
            )
        except (OSError, csv.Error, ValueError) as exc:
            print(f"ERROR: evals/{folder}/results.csv: {exc}", file=sys.stderr)
            total_incomplete += 1
            continue
        total_evaluated += evaluated
        total_skipped += skipped
        total_incomplete += incomplete
        print(
            f"{folder}: {evaluated} evaluada(s), {skipped} omitida(s), "
            f"{incomplete} incompleta(s)."
        )

    print(
        f"Total: {total_evaluated} evaluada(s), {total_skipped} omitida(s), "
        f"{total_incomplete} incompleta(s)."
    )
    return 1 if total_incomplete else 0


def main() -> int:
    """Evaluate captured sessions for one creator or all creators.

    Returns:
        Process exit code.
    """
    parser = argparse.ArgumentParser(
        description=(
            "Evalúa trazas ya capturadas; no ejecuta creadores ni casos. "
            "Usa Gemini 3.5 Flash Lite y la API Gemini Decisions "
            "(modelo gemini-decision-1 por defecto)."
        )
    )
    parser.add_argument(
        "-c",
        "--creator",
        choices=(*CREATOR_FOLDERS, "all"),
        default="all",
        help="Creador a evaluar; por defecto procesa los cuatro.",
    )
    args = parser.parse_args()
    return asyncio.run(_run(args.creator))


if __name__ == "__main__":
    raise SystemExit(main())
