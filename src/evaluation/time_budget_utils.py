import csv
import json
import math
import typing as t
from pathlib import Path


TIME_BUDGET_REPORT_JSON = "time_budget_report.json"
TIME_BUDGET_REPORT_CSV = "time_budget_report.csv"


class TimeBudgetParseError(ValueError):
    pass



def format_minutes_label(minutes: float) -> str:
    return f"{float(minutes):g}m"



def parse_time_budget_values(raw_values: t.Iterable[t.Any]) -> t.List[float]:
    budgets: t.List[float] = []
    for raw in raw_values:
        if raw is None:
            continue
        for part in str(raw).split(","):
            text = part.strip()
            if not text:
                continue
            try:
                value = float(text)
            except ValueError as e:
                raise TimeBudgetParseError(f"invalid minute budget: {text}") from e
            if not math.isfinite(value) or value <= 0:
                raise TimeBudgetParseError(
                    f"minute budget must be a positive finite number, got: {text}"
                )
            budgets.append(value)
    return normalize_time_budgets(budgets)



def normalize_time_budgets(budgets: t.Iterable[t.Any]) -> t.List[float]:
    normalized = sorted({float(x) for x in budgets if x is not None})
    for value in normalized:
        if not math.isfinite(value) or value <= 0:
            raise TimeBudgetParseError(
                f"minute budget must be a positive finite number, got: {value}"
            )
    return normalized



def resolve_time_budget_checkpoints(
    max_minutes_per_example: t.Optional[float],
    time_budget_checkpoints_minutes: t.Optional[t.Iterable[t.Any]] = None,
) -> t.List[float]:
    budgets = normalize_time_budgets(time_budget_checkpoints_minutes or [])
    if max_minutes_per_example is not None:
        budgets = normalize_time_budgets([*budgets, float(max_minutes_per_example)])
    return budgets



def max_time_budget_minutes(
    budgets: t.Optional[t.Iterable[t.Any]],
) -> t.Optional[float]:
    normalized = normalize_time_budgets(budgets or [])
    return normalized[-1] if normalized else None



def time_budget_suffix(budgets: t.Iterable[float]) -> str:
    normalized = normalize_time_budgets(budgets)
    if not normalized:
        return ""
    if len(normalized) == 1:
        return f"_timeout_{format_minutes_label(normalized[0])}"
    joined = "-".join(format_minutes_label(x).replace("m", "") for x in normalized)
    return f"_timeouts_{joined}m"



def build_time_budget_outcome(
    *,
    elapsed_seconds: float,
    success: bool,
    timed_out: bool,
    checkpoints_minutes: t.Iterable[float],
    error: t.Optional[str] = None,
) -> t.Dict[str, t.Any]:
    elapsed = max(float(elapsed_seconds), 0.0)
    budgets = normalize_time_budgets(checkpoints_minutes)
    solved_at_seconds: t.Optional[float] = elapsed if success else None
    success_by_budget = {
        format_minutes_label(minutes): bool(
            success and solved_at_seconds is not None and solved_at_seconds <= minutes * 60.0
        )
        for minutes in budgets
    }
    return {
        "elapsed_seconds": elapsed,
        "success": bool(success),
        "timed_out": bool(timed_out),
        "solved_at_seconds": solved_at_seconds,
        "success_by_budget": success_by_budget,
        "error": error,
    }



def summarize_time_budget_outcomes(
    *,
    example_names: t.Sequence[str],
    checkpoints_minutes: t.Iterable[float],
    per_example_outcomes: t.Mapping[str, t.Mapping[str, t.Any]],
) -> t.Dict[str, t.Any]:
    budgets = normalize_time_budgets(checkpoints_minutes)
    per_budget: t.List[t.Dict[str, t.Any]] = []
    per_example: t.List[t.Dict[str, t.Any]] = []
    total = len(example_names)

    for minutes in budgets:
        label = format_minutes_label(minutes)
        successes = 0
        known = 0
        timed_out = 0
        for example_name in example_names:
            outcome = per_example_outcomes.get(example_name)
            if outcome is None:
                continue
            known += 1
            solved_at_seconds = outcome.get("solved_at_seconds")
            if solved_at_seconds is not None:
                if bool(outcome.get("success", False)) and float(solved_at_seconds) <= minutes * 60.0:
                    successes += 1
            elif bool((outcome.get("success_by_budget") or {}).get(label)):
                successes += 1
            if bool(outcome.get("timed_out")):
                timed_out += 1
        per_budget.append(
            {
                "minutes": float(minutes),
                "label": label,
                "successes": successes,
                "total_examples": total,
                "known_examples": known,
                "success_rate": (successes / total) if total > 0 else 0.0,
                "timed_out_examples": timed_out,
            }
        )

    for example_name in example_names:
        outcome = dict(per_example_outcomes.get(example_name) or {})
        success_by_budget = outcome.get("success_by_budget") or {}
        solved_at_seconds = outcome.get("solved_at_seconds")
        computed_success_by_budget = {
            format_minutes_label(minutes): bool(
                bool(outcome.get("success", False))
                and solved_at_seconds is not None
                and float(solved_at_seconds) <= minutes * 60.0
            )
            if solved_at_seconds is not None
            else bool(success_by_budget.get(format_minutes_label(minutes), False))
            for minutes in budgets
        }
        per_example.append(
            {
                "example_name": example_name,
                "status": outcome.get("status") or ("completed" if outcome else "in_progress"),
                "success": bool(outcome.get("success", False)),
                "timed_out": bool(outcome.get("timed_out", False)),
                "elapsed_seconds": outcome.get("elapsed_seconds"),
                "solved_at_seconds": solved_at_seconds,
                "error": outcome.get("error"),
                "success_by_budget": computed_success_by_budget,
            }
        )

    return {
        "tracked_minutes": budgets,
        "max_minutes_per_example": budgets[-1] if budgets else None,
        "total_examples": total,
        "per_budget": per_budget,
        "per_example": per_example,
    }



def write_time_budget_report(
    *,
    directory_path: Path,
    example_names: t.Sequence[str],
    checkpoints_minutes: t.Iterable[float],
    per_example_outcomes: t.Mapping[str, t.Mapping[str, t.Any]],
) -> t.Dict[str, t.Any]:
    summary = summarize_time_budget_outcomes(
        example_names=example_names,
        checkpoints_minutes=checkpoints_minutes,
        per_example_outcomes=per_example_outcomes,
    )

    json_path = directory_path / TIME_BUDGET_REPORT_JSON
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    budgets = normalize_time_budgets(checkpoints_minutes)
    csv_path = directory_path / TIME_BUDGET_REPORT_CSV
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "example_name",
                "status",
                "success",
                "timed_out",
                "elapsed_seconds",
                "solved_at_seconds",
                "error",
                *[f"success_by_{format_minutes_label(minutes)}" for minutes in budgets],
            ]
        )
        for row in summary["per_example"]:
            success_by_budget = t.cast(t.Dict[str, t.Any], row.get("success_by_budget") or {})
            writer.writerow(
                [
                    row.get("example_name"),
                    row.get("status"),
                    row.get("success"),
                    row.get("timed_out"),
                    row.get("elapsed_seconds"),
                    row.get("solved_at_seconds"),
                    row.get("error") or "",
                    *[
                        success_by_budget.get(format_minutes_label(minutes), False)
                        for minutes in budgets
                    ],
                ]
            )

    return summary



def load_time_budget_report(directory_path: Path) -> t.Tuple[t.List[float], t.Dict[str, t.Dict[str, t.Any]]]:
    path = directory_path / TIME_BUDGET_REPORT_JSON
    if not path.exists():
        return [], {}

    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    budgets = normalize_time_budgets(data.get("tracked_minutes") or [])
    outcomes: t.Dict[str, t.Dict[str, t.Any]] = {}
    for row in data.get("per_example") or []:
        if not isinstance(row, dict):
            continue
        example_name = str(row.get("example_name") or "").strip()
        if not example_name:
            continue
        outcomes[example_name] = {
            "status": row.get("status") or "completed",
            "success": bool(row.get("success", False)),
            "timed_out": bool(row.get("timed_out", False)),
            "elapsed_seconds": row.get("elapsed_seconds"),
            "solved_at_seconds": row.get("solved_at_seconds"),
            "error": row.get("error"),
            "success_by_budget": dict(row.get("success_by_budget") or {}),
        }
    return budgets, outcomes
