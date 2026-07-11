import json
import math
import random
import re
import typing as t
from logging import getLogger

LOGGER = getLogger(__name__)


def estimate_lemma_difficulty(lemma_statement: str) -> int:
    score = 0

    forall_count = len(re.findall(r"\bforall\b", lemma_statement))
    score += forall_count * 5

    exists_count = len(re.findall(r"\bexists\b", lemma_statement))
    score += exists_count * 8

    and_count = len(re.findall(r"/\\", lemma_statement))
    or_count = len(re.findall(r"\\/", lemma_statement))
    impl_count = len(re.findall(r"->", lemma_statement))
    score += (and_count + or_count + impl_count) * 3

    eq_count = len(re.findall(r"(?<![<>:])=(?![>])", lemma_statement))
    lt_count = len(re.findall(r"<(?![=>])", lemma_statement))
    gt_count = len(re.findall(r"(?<![-=])>(?!=)", lemma_statement))
    le_count = len(re.findall(r"<=", lemma_statement))
    ge_count = len(re.findall(r">=", lemma_statement))
    ne_count = len(re.findall(r"<>", lemma_statement))
    score += (eq_count + lt_count + gt_count + le_count + ge_count + ne_count) * 2

    func_patterns = [
        r"\blength\b",
        r"\bnth\b",
        r"\bsum\b",
        r"\bcount\b",
        r"\breverse\b",
        r"\bmap\b",
        r"\bfilter\b",
        r"\bfold\b",
        r"\bIn\b",
        r"\bcontains\b",
        r"\bappend\b",
    ]
    for pattern in func_patterns:
        score += len(re.findall(pattern, lemma_statement))

    for op in (r"\+\+", r"::", r"\[\]"):
        score += len(re.findall(op, lemma_statement)) * 2

    arith_count = len(re.findall(r"[+\-*/]", lemma_statement))
    score += arith_count

    max_depth = 0
    current_depth = 0
    for char in lemma_statement:
        if char == "(":
            current_depth += 1
            max_depth = max(max_depth, current_depth)
        elif char == ")":
            current_depth -= 1
    score += max_depth * 2

    score += len(lemma_statement) // 50
    return score


def _aggregate_difficulty(difficulties: t.List[float], aggregation: str) -> float:
    if not difficulties:
        return 0.0
    if aggregation == "max":
        return float(max(difficulties))
    if aggregation == "mean":
        return float(sum(difficulties) / len(difficulties))
    if aggregation == "sum":
        return float(sum(difficulties))
    LOGGER.warning(f"Unknown aggregation '{aggregation}', fallback to 'max'")
    return float(max(difficulties))


def _build_candidate_scores(
    difficulties: t.List[float],
    difficulty_fn: t.Callable[[str], float],
    aggregation: str,
) -> t.Dict[str, t.Any]:
    if not difficulties:
        return {
            "max_difficulty": 0.0,
            "total_difficulty": 0.0,
            "avg_difficulty": 0.0,
            "std_difficulty": 0.0,
            "num_lemmas": 0,
            "lemma_difficulties": [],
            "difficulty_fn": getattr(difficulty_fn, "__name__", str(difficulty_fn)),
            "aggregation": aggregation,
            "aggregation_score": 0.0,
        }

    max_diff = max(difficulties)
    total_diff = sum(difficulties)
    avg_diff = total_diff / len(difficulties)
    variance = sum((d - avg_diff) ** 2 for d in difficulties) / len(difficulties)
    std_diff = math.sqrt(variance)

    return {
        "max_difficulty": float(max_diff),
        "total_difficulty": float(total_diff),
        "avg_difficulty": float(avg_diff),
        "std_difficulty": float(std_diff),
        "num_lemmas": len(difficulties),
        "lemma_difficulties": difficulties,
        "difficulty_fn": getattr(difficulty_fn, "__name__", str(difficulty_fn)),
        "aggregation": aggregation,
        "aggregation_score": _aggregate_difficulty(difficulties, aggregation),
    }


def _order_ranked_candidates(
    ranked_candidates: t.List[
        t.Tuple[
            t.List[t.Tuple[str, str]],
            t.Tuple[str, str],
            int,
            int,
            t.Dict[str, t.Any],
        ]
    ],
    ranking_strategy: str,
    random_seed: int,
) -> t.List[
    t.Tuple[
        t.List[t.Tuple[str, str]],
        t.Tuple[str, str],
        int,
        int,
        t.Dict[str, t.Any],
    ]
]:
    zero_lemma = [c for c in ranked_candidates if len(c[0]) == 0]
    non_zero = [c for c in ranked_candidates if len(c[0]) > 0]

    if ranking_strategy == "random":
        rng = random.Random(int(random_seed))
        rng.shuffle(non_zero)
        return zero_lemma + non_zero

    non_zero.sort(
        key=lambda x: (
            x[4].get("aggregation_score", x[4].get("max_difficulty", 0.0)),
            x[4].get("std_difficulty", 0.0),
            x[4].get("total_difficulty", 0.0),
            int(x[2]),
        )
    )
    return zero_lemma + non_zero


def rank_decomposition_candidates(
    candidates: t.List[t.Tuple[t.List[t.Tuple[str, str]], t.Tuple[str, str], int, int]],
    difficulty_fn: t.Optional[t.Callable[[str], float]] = None,
    aggregation: str = "max",
    ranking_strategy: str = "weighted",
    random_seed: int = 0,
) -> t.List[
    t.Tuple[t.List[t.Tuple[str, str]], t.Tuple[str, str], int, int, t.Dict[str, t.Any]]
]:
    if difficulty_fn is None:
        difficulty_fn = estimate_lemma_difficulty

    ranked_candidates = []
    for lemmas, target_pair, response_idx, attempt_num in candidates:
        difficulties = [difficulty_fn(lemma_stmt) for lemma_stmt, _ in lemmas]
        scores = _build_candidate_scores(difficulties, difficulty_fn, aggregation)
        scores["ranking_strategy"] = ranking_strategy
        ranked_candidates.append(
            (lemmas, target_pair, response_idx, attempt_num, scores)
        )

    return _order_ranked_candidates(
        ranked_candidates, ranking_strategy=ranking_strategy, random_seed=random_seed
    )


def _build_decomposition_evaluation_prompt(
    original_statement: str,
    candidates: t.List[t.Tuple[t.List[t.Tuple[str, str]], t.Tuple[str, str], int, int]],
    context_lemmas: t.Optional[t.List[str]] = None,
) -> str:
    def _extract_decl_name(stmt: str) -> str:
        m = re.search(
            r"^\s*(?:Lemma|Theorem|Fact|Remark|Corollary|Proposition|Example)\s+([a-zA-Z_][a-zA-Z0-9_']*)\b",
            stmt or "",
            flags=re.MULTILINE,
        )
        return m.group(1) if m else "unnamed"

    candidates_desc = []
    for idx, (lemmas, target_pair, _, _) in enumerate(candidates, 1):
        desc = f"[{idx}] Decomposition:\n"
        desc += "    Sublemmas:\n"
        for lemma_stmt, _lemma_proof in lemmas:
            name = _extract_decl_name(lemma_stmt)
            one_line = " ".join((lemma_stmt or "").split())
            desc += f"      - {name}: {one_line}\n"
        target_stmt, _target_proof = target_pair
        target_name = _extract_decl_name(target_stmt)
        target_one_line = " ".join((target_stmt or "").split())
        desc += f"    Target: {target_name}: {target_one_line}\n"
        candidates_desc.append(desc)

    candidates_text = "\n".join(candidates_desc)

    context_text = ""
    if context_lemmas:
        context_text = "## Available Context Lemmas\n\n"
        for lemma in context_lemmas[:10]:
            context_text += f"- {lemma}\n"
        context_text += "\n"

    return f"""You are an expert in Coq theorem proving and mathematical logic. Your task is to evaluate lemma decomposition strategies for their likelihood of success.

## Context

Original Theorem Statement:
```coq
{original_statement}
```

{context_text}## Decomposition Candidates

{candidates_text}

## Evaluation Criteria

For each decomposition, consider:

1. **Logical Correctness**: Do the sublemmas logically imply the target?
2. **Provability**: Are the sublemmas likely to be provable?
3. **Complexity**: Are the sublemmas simpler than the original?
4. **Dependencies**: Are there hidden dependencies between sublemmas?
5. **Completeness**: Is any crucial information missing?

## Common Issues to Watch For

- **Too Strong**: Sublemma is stronger than necessary
- **Missing Steps**: Gap between sublemmas and target
- **Circular Logic**: Sublemma assumes what needs to be proved
- **Unprovable**: Sublemma is false or requires external knowledge
- **Overly Complex**: Sublemma is not simpler than the original

## Output Format

Provide a JSON object with the following structure:

```json
{{
  "evaluations": [
    {{
      "id": 1,
      "feasibility_score": 8,
      "is_valid": true,
      "issues": [],
      "strengths": ["Lemmas are independent", "Clear logical flow"],
      "reasoning": "This decomposition breaks down the problem into two manageable parts..."
    }},
    {{
      "id": 2,
      "feasibility_score": 3,
      "is_valid": false,
      "issues": ["Sublemma 2 is too strong", "Missing intermediate step"],
      "strengths": [],
      "reasoning": "The second sublemma assumes properties that are hard to prove..."
    }}
  ],
  "valid_ids": [1, 3, 5],
  "recommended_order": [1, 3, 5, 4, 6]
}}
```

## Scoring Guide

- **9-10**: Excellent decomposition, very likely to succeed
- **7-8**: Good decomposition, reasonable chance of success
- **5-6**: Mediocre, might work but has issues
- **3-4**: Poor, significant problems
- **0-2**: Very unlikely to work, fundamental issues

Mark as `is_valid: false` if the decomposition has fatal flaws (e.g., logically incorrect, circular reasoning, overly complex).

Now evaluate the decompositions. Output ONLY the JSON object, no additional text:"""


def llm_evaluate_decompositions(
    original_statement: str,
    candidates: t.List[t.Tuple[t.List[t.Tuple[str, str]], t.Tuple[str, str], int, int]],
    config: t.Any,
    usage_tracker: t.Optional[t.Any] = None,
    context_lemmas: t.Optional[t.List[str]] = None,
) -> t.Dict[int, t.Dict[str, t.Any]]:
    from src.llm import chat
    from src.llm.types import OpenaiChatPromptConfig, UserMessage

    prompt = _build_decomposition_evaluation_prompt(
        original_statement, candidates, context_lemmas
    )
    messages = [UserMessage(content=prompt)]

    llm_config = OpenaiChatPromptConfig(
        model=getattr(config, "llm_ranking_model", config.model),
        temperature=getattr(config, "llm_ranking_temperature", 0.3),
        n=1,
    )

    response_text = ""
    try:
        assistant_msgs, llm_usage = chat(messages, llm_config)
        if usage_tracker is not None:
            usage_tracker.add_child(llm_usage)

        response_text = assistant_msgs[0].content if assistant_msgs else ""

        def _json_candidates(text: str) -> t.Iterable[str]:
            if not text:
                return []
            found: t.List[str] = []
            for m in re.finditer(
                r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE
            ):
                found.append((m.group(1) or "").strip())
            found.append(text.strip())

            out: t.List[str] = []
            for c in found:
                start = c.find("{")
                end = c.rfind("}")
                if start != -1 and end != -1 and end > start:
                    out.append(c[start : end + 1])
            return out

        evaluation_data = None
        last_error: t.Optional[Exception] = None
        for json_text in _json_candidates(response_text):
            try:
                evaluation_data = json.loads(json_text)
                if isinstance(evaluation_data, dict):
                    break
            except Exception as e:
                last_error = e
                continue

        if evaluation_data is None:
            raise json.JSONDecodeError(
                msg=f"No valid JSON object found (last_error={last_error})",
                doc=response_text,
                pos=0,
            )

        evaluations = {}
        for eval_item in evaluation_data.get("evaluations", []):
            idx = eval_item["id"]
            evaluations[idx] = {
                "score": float(eval_item.get("feasibility_score", 5.0)),
                "is_valid": bool(eval_item.get("is_valid", True)),
                "issues": eval_item.get("issues", []),
                "strengths": eval_item.get("strengths", []),
                "reasoning": eval_item.get("reasoning", ""),
            }

        LOGGER.info(f"LLM evaluated {len(evaluations)} decompositions")
        return evaluations

    except json.JSONDecodeError as e:
        LOGGER.warning(f"Failed to parse LLM evaluation response: {e}")
        return {
            idx + 1: {
                "score": 0.0,
                "is_valid": False,
                "issues": ["LLM evaluation JSON parse failed"],
                "strengths": [],
                "reasoning": "LLM evaluation failed (JSON parse), falling back to heuristic ranking",
            }
            for idx in range(len(candidates))
        }
    except Exception as e:
        LOGGER.warning(f"LLM evaluation failed: {e}")
        return {
            idx + 1: {
                "score": 6.0,
                "is_valid": True,
                "issues": [],
                "strengths": [],
                "reasoning": f"LLM evaluation error: {str(e)}",
            }
            for idx in range(len(candidates))
        }


def rank_decomposition_candidates_with_llm(
    candidates: t.List[t.Tuple[t.List[t.Tuple[str, str]], t.Tuple[str, str], int, int]],
    original_statement: str,
    config: t.Any,
    usage_tracker: t.Optional[t.Any] = None,
    context_lemmas: t.Optional[t.List[str]] = None,
    difficulty_fn: t.Optional[t.Callable[[str], float]] = None,
    aggregation: str = "max",
    ranking_strategy: str = "weighted",
    random_seed: int = 0,
) -> t.List[
    t.Tuple[t.List[t.Tuple[str, str]], t.Tuple[str, str], int, int, t.Dict[str, t.Any]]
]:
    if not candidates:
        return []

    if difficulty_fn is None:
        difficulty_fn = estimate_lemma_difficulty

    enable_llm = getattr(config, "enable_llm_decomposition_ranking", True)
    enable_difficulty_ranking = getattr(
        config, "enable_decomposition_difficulty_ranking", True
    )

    zero_lemma_cands = [c for c in candidates if len(c[0]) == 0]
    if zero_lemma_cands:
        non_zero_cands = [c for c in candidates if len(c[0]) > 0]
        zero_ranked = [
            (
                lemmas,
                target_pair,
                response_idx,
                attempt_num,
                {
                    **_build_candidate_scores([], difficulty_fn, aggregation),
                    "ranking_strategy": ranking_strategy,
                    "difficulty_ranking_enabled": enable_difficulty_ranking,
                    "llm_filtering_enabled": False,
                },
            )
            for (lemmas, target_pair, response_idx, attempt_num) in zero_lemma_cands
        ]
        if not non_zero_cands:
            return zero_ranked
        rest = rank_decomposition_candidates(
            non_zero_cands,
            difficulty_fn=difficulty_fn,
            aggregation=aggregation,
            ranking_strategy=ranking_strategy,
            random_seed=random_seed,
        )
        return zero_ranked + rest

    if not enable_llm:
        if enable_difficulty_ranking:
            return rank_decomposition_candidates(
                candidates,
                difficulty_fn=difficulty_fn,
                aggregation=aggregation,
                ranking_strategy=ranking_strategy,
                random_seed=random_seed,
            )

        return [
            (
                lemmas,
                target_pair,
                response_idx,
                attempt_num,
                {
                    "difficulty_ranking_enabled": False,
                    "llm_filtering_enabled": False,
                },
            )
            for (lemmas, target_pair, response_idx, attempt_num) in candidates
        ]

    llm_evaluations = llm_evaluate_decompositions(
        original_statement, candidates, config, usage_tracker, context_lemmas
    )

    min_score_threshold = getattr(config, "llm_min_score_threshold", 5.0)
    max_fallback = getattr(config, "max_fallback_candidates", 3)

    valid_candidates: t.List[
        t.Tuple[
            t.Tuple[t.List[t.Tuple[str, str]], t.Tuple[str, str], int, int],
            t.Dict[str, t.Any],
        ]
    ] = []

    for idx, candidate in enumerate(candidates, 1):
        eval_result = llm_evaluations.get(idx)
        if eval_result is None:
            valid_candidates.append(
                (
                    candidate,
                    {
                        "score": 6.0,
                        "is_valid": True,
                        "issues": [],
                        "strengths": [],
                        "reasoning": "",
                    },
                )
            )
            continue

        if not eval_result["is_valid"] or eval_result["score"] < min_score_threshold:
            continue

        valid_candidates.append((candidate, eval_result))

    if not valid_candidates:
        if enable_difficulty_ranking:
            heuristic_ranked = rank_decomposition_candidates(
                candidates,
                difficulty_fn=difficulty_fn,
                aggregation=aggregation,
                ranking_strategy=ranking_strategy,
                random_seed=random_seed,
            )
            return heuristic_ranked[:max_fallback]

        out = []
        for idx, (lemmas, target_pair, response_idx, attempt_num) in enumerate(
            candidates[:max_fallback], 1
        ):
            llm_eval = llm_evaluations.get(idx) or {}
            out.append(
                (
                    lemmas,
                    target_pair,
                    response_idx,
                    attempt_num,
                    {
                        "difficulty_ranking_enabled": False,
                        "llm_filtering_enabled": True,
                        "llm_score": float(llm_eval.get("score", 0.0)),
                        "llm_is_valid": bool(llm_eval.get("is_valid", False)),
                        "llm_issues": llm_eval.get("issues", []),
                        "llm_strengths": llm_eval.get("strengths", []),
                        "llm_reasoning": llm_eval.get("reasoning", ""),
                    },
                )
            )
        return out

    ranked_candidates = []
    if not enable_difficulty_ranking:
        for candidate, llm_eval in valid_candidates:
            lemmas, target_pair, response_idx, attempt_num = candidate
            ranked_candidates.append(
                (
                    lemmas,
                    target_pair,
                    response_idx,
                    attempt_num,
                    {
                        "difficulty_ranking_enabled": False,
                        "llm_filtering_enabled": True,
                        "llm_score": float(llm_eval.get("score", 0.0)),
                        "llm_is_valid": bool(llm_eval.get("is_valid", True)),
                        "llm_issues": llm_eval.get("issues", []),
                        "llm_strengths": llm_eval.get("strengths", []),
                        "llm_reasoning": llm_eval.get("reasoning", ""),
                    },
                )
            )
        return ranked_candidates

    for candidate, llm_eval in valid_candidates:
        lemmas, target_pair, response_idx, attempt_num = candidate
        difficulties = [difficulty_fn(lemma_stmt) for lemma_stmt, _ in lemmas]
        heuristic_scores = _build_candidate_scores(
            difficulties, difficulty_fn, aggregation
        )
        full_scores = {
            **heuristic_scores,
            "ranking_strategy": ranking_strategy,
            "difficulty_ranking_enabled": True,
            "llm_filtering_enabled": True,
            "llm_score": float(llm_eval.get("score", 0.0)),
            "llm_is_valid": bool(llm_eval.get("is_valid", True)),
            "llm_issues": llm_eval.get("issues", []),
            "llm_strengths": llm_eval.get("strengths", []),
            "llm_reasoning": llm_eval.get("reasoning", ""),
        }
        ranked_candidates.append(
            (lemmas, target_pair, response_idx, attempt_num, full_scores)
        )

    return _order_ranked_candidates(
        ranked_candidates, ranking_strategy=ranking_strategy, random_seed=random_seed
    )
