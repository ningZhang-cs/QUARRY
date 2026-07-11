#!/usr/bin/env python3


from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path
import pickle
import re
import sys
import time
import typing as t

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.dataset import Example
from src.evaluation.recursive_decompose.run_recursive_decompose_for_example import (
    run_recursive_decompose_for_example,
)


class _NullTqdm:
    def update(self, n: int = 1) -> None:
        return None


def _null_tqdm_func(*args: t.Any, **kwargs: t.Any) -> _NullTqdm:
    return _NullTqdm()


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)


def _worker(payload: t.Dict[str, t.Any]) -> t.Dict[str, t.Any]:
    idx: int = payload["idx"]
    ex: Example = payload["example"]
    out_dir = Path(payload["out_dir"])
    items_dir = out_dir / "items"
    proofs_dir = out_dir / "proofs"
    trace_root = out_dir / "traces"
    item_path = items_dir / f"{idx:03d}_{_safe_name(ex.name)}.json"

    if payload["resume"] and item_path.exists():
        return json.loads(item_path.read_text(encoding="utf-8"))

    trace_dir = str((trace_root / ex.name).resolve()) if payload["trace"] else None
    t0 = time.monotonic()
    _ex, proof_code, usage, leaf_solved, _ref_stats, run_meta = run_recursive_decompose_for_example(
        example=ex,
        directory_path=out_dir,
        lemma_context="preceding-lemmas-only",
        enable_hammer=True,
        hammer_timeout=payload["hammer_timeout"],
        max_recursion_depth=payload["max_depth"],
        model=payload["model"],
        rollout=payload["rollout"],
        max_requests_per_example=payload["max_requests"],
        use_direct_proof_prompt=payload["use_direct_proof"],
        only_direct_proof=False,
        enable_refinement=False,
        enable_decomposition_difficulty_ranking=payload["enable_ranking"],
        enable_llm_decomposition_ranking=False,
        difficulty_model_path=payload["difficulty_model"],
        ranking_strategy=payload["ranking_strategy"],
        ranking_aggregation=payload["ranking_aggregation"],
        ranking_random_seed=payload["ranking_random_seed"],
        online_top_b=payload["online_top_b"],
        online_try_all_topb=payload["online_try_all_topb"],
        trace_enabled=payload["trace"],
        trace_dir=trace_dir,
        trace_run_id=payload["run_id"],
        trace_write_intros_state=payload["trace"],
        max_minutes_per_example=payload["max_minutes"],
        tqdm_func=_null_tqdm_func,
        global_tqdm=_NullTqdm(),
    )
    elapsed = time.monotonic() - t0
    solved = bool(proof_code)
    if solved:
        proofs_dir.mkdir(parents=True, exist_ok=True)
        (proofs_dir / f"{idx:03d}_{_safe_name(ex.name)}.proof.txt").write_text(
            proof_code, encoding="utf-8"
        )

    rec = {
        "idx": idx,
        "name": ex.name,
        "project": ex.location.project_name.split("/")[-1],
        "file": ex.location.file_name,
        "lemma": ex.location.lemma_name,
        "solved": solved,
        "leaf_solved": bool(leaf_solved),
        "timed_out": bool(run_meta.get("timed_out", False)),
        "error": run_meta.get("error"),
        "elapsed_sec": round(float(run_meta.get("elapsed_seconds", elapsed)), 2),
        "llm_requests": int(getattr(usage, "num_requests", 0) or 0),
        "prompt_tokens": int(getattr(usage, "num_input_tokens", 0) or 0),
        "completion_tokens": int(getattr(usage, "num_output_tokens", 0) or 0),
        "total_tokens": int(getattr(usage, "num_tokens", 0) or 0),
        "proof_len": len(proof_code) if proof_code else 0,
    }
    items_dir.mkdir(parents=True, exist_ok=True)
    item_path.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset-pkl", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--difficulty-model", default="repro_tools/models/difficulty_model_200.json")
    ap.add_argument("--disable-ranking", action="store_true")
    ap.add_argument("--ranking-strategy", default="weighted", choices=["weighted", "random"])
    ap.add_argument("--ranking-aggregation", default="max", choices=["max", "mean", "sum"])
    ap.add_argument("--ranking-random-seed", type=int, default=0)
    ap.add_argument("--model", default="openai/gpt-5.2")
    ap.add_argument("--rollout", type=int, default=8)
    ap.add_argument("--online-top-b", type=int, default=1)
    ap.add_argument("--online-try-all-topb", action="store_true")
    ap.add_argument("--max-depth", type=int, default=5)
    ap.add_argument("--max-requests", type=int, default=60)
    ap.add_argument("--max-minutes", type=float, default=10.0)
    ap.add_argument("--hammer-timeout", type=int, default=30)
    ap.add_argument("--use-direct-proof", action="store_true", default=False)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--run-id", default="online_eval")
    ap.add_argument("--lemmas", default="", help="Optional comma-separated example names filter")
    ap.add_argument("--limit", type=int, default=0, help="Optional first N examples")
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ds: t.List[Example] = pickle.load(open(args.dataset_pkl, "rb"))

    if args.lemmas.strip():
        want = {x.strip() for x in args.lemmas.split(",") if x.strip()}
        indexed = [(i, ex) for i, ex in enumerate(ds) if ex.name in want]
    else:
        indexed = list(enumerate(ds))
    if args.limit > 0:
        indexed = indexed[: args.limit]

    enable_ranking = not args.disable_ranking
    diff_model = args.difficulty_model if enable_ranking else None

    payloads = [
        {
            "idx": i,
            "example": ex,
            "out_dir": str(out_dir),
            "hammer_timeout": args.hammer_timeout,
            "max_depth": args.max_depth,
            "model": args.model,
            "rollout": args.rollout,
            "max_requests": args.max_requests,
            "use_direct_proof": args.use_direct_proof,
            "enable_ranking": enable_ranking,
            "difficulty_model": diff_model,
            "ranking_strategy": args.ranking_strategy,
            "ranking_aggregation": args.ranking_aggregation,
            "ranking_random_seed": args.ranking_random_seed,
            "online_top_b": args.online_top_b,
            "online_try_all_topb": args.online_try_all_topb,
            "trace": args.trace,
            "run_id": args.run_id,
            "max_minutes": args.max_minutes,
            "resume": args.resume,
        }
        for i, ex in indexed
    ]

    print(
        f"Starting eval: n={len(payloads)}, workers={args.workers}, model={args.model}, "
        f"k={args.rollout}, B={args.online_top_b}, try_all={args.online_try_all_topb}, depth={args.max_depth}, "
        f"max_req={args.max_requests}, max_min={args.max_minutes}, hammer={args.hammer_timeout}s, "
        f"ranking={enable_ranking}, diff_model={diff_model}",
        flush=True,
    )

    t_start = time.monotonic()
    records: t.List[t.Dict[str, t.Any]] = []
    solved_cnt = 0
    leaf_cnt = 0
    timeout_cnt = 0
    req_sum = 0
    tok_sum = 0

    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futs = [pool.submit(_worker, p) for p in payloads]
        for fut in as_completed(futs):
            rec = fut.result()
            records.append(rec)
            if rec["solved"]:
                solved_cnt += 1
            if rec["leaf_solved"]:
                leaf_cnt += 1
            if rec["timed_out"]:
                timeout_cnt += 1
            req_sum += rec["llm_requests"]
            tok_sum += rec["total_tokens"]
            done = len(records)
            wall = time.monotonic() - t_start
            flag = (
                "OK-LEAF"
                if (rec["solved"] and rec["leaf_solved"])
                else ("OK-DEC " if rec["solved"] else ("TIMEOUT" if rec["timed_out"] else "FAIL   "))
            )
            print(
                f"[{done:3d}/{len(payloads)}] {flag} | {solved_cnt}/{done} ({100.0*solved_cnt/done:5.1f}%) | "
                f"t={rec['elapsed_sec']:5.1f}s req={rec['llm_requests']:2d} tok={rec['total_tokens']:6d} | "
                f"wall={wall/60.0:4.1f}m | {rec['name']}",
                flush=True,
            )

    records.sort(key=lambda r: r["idx"])
    wall_total = time.monotonic() - t_start

    checkpoints = {}
    for cp in (1.0, 2.0, 3.0, 5.0, 10.0):
        if cp <= args.max_minutes + 1e-6:
            c = sum(1 for r in records if r["solved"] and r["elapsed_sec"] <= cp * 60.0)
            checkpoints[f"{int(cp)}m"] = {
                "solved": c,
                "rate": round(c / max(1, len(records)), 4),
            }

    summary = {
        "total": len(records),
        "solved": solved_cnt,
        "success_rate": round(solved_cnt / max(1, len(records)), 4),
        "leaf_solved": leaf_cnt,
        "decomp_solved": solved_cnt - leaf_cnt,
        "timed_out": timeout_cnt,
        "wall_seconds": round(wall_total, 2),
        "wall_minutes": round(wall_total / 60.0, 2),
        "total_llm_requests": req_sum,
        "avg_llm_requests": round(req_sum / max(1, len(records)), 2),
        "total_tokens": tok_sum,
        "avg_tokens": round(tok_sum / max(1, len(records)), 1),
        "checkpoints": checkpoints,
        "config": vars(args),
    }

    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (out_dir / "records.json").write_text(json.dumps(records, indent=2), encoding="utf-8")
    print("\n=== SUMMARY ===", flush=True)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
