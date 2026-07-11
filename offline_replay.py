from __future__ import annotations
import argparse
import json
import random
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_TRACE_DIRS = [
    SCRIPT_DIR / "experiments" / "coqgym100_model200_max" / "traces",
    SCRIPT_DIR / "experiments" / "wigderson100_model200_max" / "traces",
    SCRIPT_DIR / "experiments" / "transbench58_model200_max" / "traces",
]


_ABORT_OUTCOME_MARKERS = (
    "timeout",
    "time_budget",
    "budget_exhausted",
    "aborted",
    "cancelled",
    "skipped",
)
_DUP_OUTCOME_RE = re.compile(r"aborted_duplicate_of_r(\d+)", flags=re.IGNORECASE)


def _normalize_statement(stmt: str) -> str:
    return re.sub(r"\s+", " ", (stmt or "")).strip()


def _is_aborted_outcome(orec: Dict[str, Any]) -> bool:
    if orec.get("aborted") is True:
        return True
    txt = f"{orec.get('status', '')} {orec.get('note', '')}".lower()
    return any(m in txt for m in _ABORT_OUTCOME_MARKERS)


def _resolve_direct_outcome(
    cand: Dict[str, Any],
    node_cands: List[Dict[str, Any]],
    outcomes_by_id: Dict[str, Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    cid = cand.get("candidate_id")
    if not cid or cid not in outcomes_by_id:
        return None
    orec = outcomes_by_id[cid]
    if not _is_aborted_outcome(orec):
        return orec
    m = _DUP_OUTCOME_RE.search(str(orec.get("note") or ""))
    if not m:
        return None
    ref_ridx = int(m.group(1))
    for sib in node_cands:
        if int(sib.get("response_idx", -1) or -1) == ref_ridx:
            scid = sib.get("candidate_id")
            if scid and scid in outcomes_by_id and not _is_aborted_outcome(outcomes_by_id[scid]):
                return outcomes_by_id[scid]
    return None


def _agg_score(scores: Dict[str, Any], aggregation: str) -> float:
    if not scores:
        return float("inf")
    diffs = scores.get("lemma_difficulties")
    if diffs:
        vals = [float(x) for x in diffs]
        if aggregation == "mean":
            return sum(vals) / len(vals)
        if aggregation == "sum":
            return sum(vals)
        return max(vals)
    if scores.get("aggregation") in (None, aggregation) and scores.get("aggregation_score") is not None:
        return float(scores["aggregation_score"])
    return float("inf")


def _cand_lemma_count(cand: Dict[str, Any]) -> int:
    return len([s for s in (cand.get("lemmas") or []) if str(s).strip()])


def replay_single(
    ex_dir: Path,
    *,
    budget_b: int = 1,
    max_depth: Optional[int] = None,
    ranking_strategy: str = "weighted",
    ranking_aggregation: str = "max",
    ranking_random_seed: int = 0,
    random_over: str = "valid",
) -> Dict[str, Any]:
    candidates_path = ex_dir / "candidates.jsonl"
    nodes_path = ex_dir / "nodes.jsonl"

    if not candidates_path.exists() or not nodes_path.exists():
        return {
            "trace_dir": str(ex_dir),
            "error": "missing files",
            "policy_solved": False,
        }

    nodes_by_id: Dict[str, Dict[str, Any]] = {}
    index_by_key: Dict[Tuple[str, int, str], str] = {}
    index_by_stmt: Dict[Tuple[str, str], List[str]] = {}

    with open(nodes_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            if (rec.get("record_type") or "node") != "node":
                continue
            node_id = rec.get("node_id")
            if not node_id:
                continue
            stmt = rec.get("goal_statement") or rec.get("goal_statement_raw") or ""
            depth = int(rec.get("depth") or 0)
            example_name = (
                rec.get("example_name")
                or rec.get("problem_id")
                or rec.get("lemma_name")
                or ex_dir.name
            )
            norm = _normalize_statement(stmt)
            if not norm:
                continue
            nodes_by_id[node_id] = {
                "node_id": node_id,
                "goal_statement": stmt,
                "depth": depth,
                "example_name": example_name,
            }
            index_by_key[(example_name, depth, norm)] = node_id
            index_by_stmt.setdefault((example_name, norm), []).append(node_id)

    for key, ids in index_by_stmt.items():
        index_by_stmt[key] = sorted(
            ids, key=lambda nid: nodes_by_id.get(nid, {}).get("depth", 0)
        )

    candidates_by_node: Dict[str, List[Dict[str, Any]]] = {}
    candidates_by_node_id_map: Dict[str, Dict[str, Dict[str, Any]]] = {}
    candidate_by_id: Dict[str, Dict[str, Any]] = {}
    outcomes_by_id: Dict[str, Dict[str, Any]] = {}
    final_verify_status: Optional[bool] = None
    final_verify_root_cid: Optional[str] = None

    with open(candidates_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:
                continue
            rt = rec.get("record_type") or "candidate"
            if rt == "candidate":
                nid = rec.get("node_id")
                cid = rec.get("candidate_id")
                if nid:
                    if cid:
                        node_map = candidates_by_node_id_map.setdefault(nid, {})
                        if cid in node_map:
                            old_scores = node_map[cid].get("scores")
                            if old_scores is not None and rec.get("scores") is None:
                                rec["scores"] = old_scores
                            node_map[cid] = rec
                        else:
                            node_map[cid] = rec
                    else:
                        candidates_by_node.setdefault(nid, []).append(rec)
                if cid:
                    old_scores = candidate_by_id.get(cid, {}).get("scores")
                    if old_scores is not None and rec.get("scores") is None:
                        rec["scores"] = old_scores
                    candidate_by_id[cid] = rec
            elif rt == "score":
                cid = rec.get("candidate_id")
                if cid:
                    if cid not in candidate_by_id:
                        candidate_by_id[cid] = {"candidate_id": cid}
                    candidate_by_id[cid]["scores"] = rec.get("scores")
            elif rt == "outcome":
                cid = rec.get("candidate_id")
                if cid:
                    outcomes_by_id[cid] = rec
            elif rt == "final_verify":
                if rec.get("verified") is not None:
                    final_verify_status = bool(rec.get("verified"))
                    final_verify_root_cid = rec.get("root_candidate_id")

    for nid, node_map in candidates_by_node_id_map.items():
        candidates_by_node.setdefault(nid, []).extend(node_map.values())

    for cands in candidates_by_node.values():
        for cand in cands:
            cid = cand.get("candidate_id")
            if cid and cid in candidate_by_id:
                scores = candidate_by_id[cid].get("scores")
                if scores is not None:
                    cand["scores"] = scores

    nodes_multi_valid = 0
    nodes_multi_outcome = 0
    pairwise_usable_nodes = 0
    for cands in candidates_by_node.values():
        valids = [c for c in cands if c.get("is_valid")]
        if len(valids) >= 2:
            nodes_multi_valid += 1
        non_aborted = []
        for c in valids:
            cid = c.get("candidate_id")
            if cid and cid in outcomes_by_id and not _is_aborted_outcome(outcomes_by_id[cid]):
                non_aborted.append(outcomes_by_id[cid])
        if len(non_aborted) >= 2:
            nodes_multi_outcome += 1
            if any(o.get("success") is True for o in non_aborted) and any(
                o.get("success") is False for o in non_aborted
            ):
                pairwise_usable_nodes += 1

    if not nodes_by_id:
        return {"trace_dir": str(ex_dir), "error": "no nodes", "policy_solved": False}

    example_name = next(iter(nodes_by_id.values())).get("example_name", ex_dir.name)
    root_nodes = [nid for nid, n in nodes_by_id.items() if n.get("depth", 0) == 0]
    root_id = (
        sorted(root_nodes)[0]
        if root_nodes
        else min(nodes_by_id.keys(), key=lambda nid: nodes_by_id[nid].get("depth", 0))
    )

    stats = {"missing_nodes": 0, "missing_children": 0, "cycles": 0, "attempts": 0}

    def ordered_candidates(node_id: str) -> List[Dict[str, Any]]:
        cands = candidates_by_node.get(node_id, [])
        if ranking_strategy == "random":
            pool = (
                [c for c in cands if c.get("is_valid")]
                if random_over == "valid"
                else list(cands)
            )
            zero_valid = [
                c for c in pool if c.get("is_valid") and _cand_lemma_count(c) == 0
            ]
            rest = [
                c for c in pool if not (c.get("is_valid") and _cand_lemma_count(c) == 0)
            ]
            rng = random.Random(ranking_random_seed)
            rng.shuffle(rest)
            return zero_valid + rest

        valid = [c for c in cands if c.get("is_valid")]
        if not valid:
            return []

        zero_valid = [c for c in valid if _cand_lemma_count(c) == 0]
        non_zero = [c for c in valid if _cand_lemma_count(c) > 0]
        scored = [
            c
            for c in non_zero
            if (c.get("scores") or {}).get("aggregation_score") is not None
            or (c.get("scores") or {}).get("lemma_difficulties")
        ]
        if scored:
            scored_sorted = sorted(
                scored,
                key=lambda c: (
                    _agg_score(c.get("scores") or {}, ranking_aggregation),
                    float((c.get("scores") or {}).get("std_difficulty", 0.0)),
                    float((c.get("scores") or {}).get("total_difficulty", 0.0)),
                    int(c.get("response_idx", 0) or 0),
                ),
            )
            return zero_valid + scored_sorted
        return zero_valid + non_zero

    def find_child(parent_depth: int, lemma_stmt: str) -> Optional[str]:
        norm = _normalize_statement(lemma_stmt)
        if not norm:
            return None
        key = (example_name, parent_depth + 1, norm)
        if key in index_by_key:
            return index_by_key[key]
        ids = index_by_stmt.get((example_name, norm)) or []
        for nid in ids:
            if nodes_by_id.get(nid, {}).get("depth", 0) >= parent_depth + 1:
                return nid
        return ids[0] if ids else None

    chosen_root_cid: Optional[str] = None

    def solve(node_id: str, depth: int, stack: Set[str]) -> bool:
        nonlocal chosen_root_cid
        if node_id in stack:
            stats["cycles"] += 1
            return False
        node = nodes_by_id.get(node_id)
        if not node:
            stats["missing_nodes"] += 1
            return False
        if max_depth is not None and depth > max_depth:
            return False
        ordered = ordered_candidates(node_id)
        if not ordered:
            return False
        attempts = 0
        for cand in ordered:
            if attempts >= max(budget_b, 1):
                break
            attempts += 1
            stats["attempts"] += 1
            if not cand.get("is_valid"):
                continue
            lemmas = [s.strip() for s in (cand.get("lemmas") or []) if str(s).strip()]
            if not lemmas:
                if cand.get("is_valid") is True:
                    if node_id == root_id:
                        chosen_root_cid = cand.get("candidate_id")
                    return True
                continue
            child_ids = [find_child(depth, lemma_stmt) for lemma_stmt in lemmas]
            if all(cid_child is None for cid_child in child_ids):
                direct_out = _resolve_direct_outcome(
                    cand, candidates_by_node.get(node_id, []), outcomes_by_id
                )
                if direct_out is not None:
                    if direct_out.get("success") is True:
                        if node_id == root_id:
                            chosen_root_cid = cand.get("candidate_id")
                        return True
                    continue
            ok = True
            for child_id in child_ids:
                if not child_id:
                    stats["missing_children"] += 1
                    ok = False
                    break
                cd = nodes_by_id.get(child_id, {}).get("depth", depth + 1)
                if not solve(child_id, cd, stack | {node_id}):
                    ok = False
                    break
            if ok:
                if node_id == root_id:
                    chosen_root_cid = cand.get("candidate_id")
                return True
        return False

    solved = solve(root_id, nodes_by_id[root_id].get("depth", 0), set())
    if solved and final_verify_status is False:
        if final_verify_root_cid is None or chosen_root_cid == final_verify_root_cid:
            solved = False
            stats["final_verify_failed"] = True
    return {
        "trace_dir": str(ex_dir),
        "example_name": example_name,
        "policy_solved": solved,
        "nodes_multi_valid": nodes_multi_valid,
        "nodes_multi_outcome": nodes_multi_outcome,
        "pairwise_usable_nodes": pairwise_usable_nodes,
        **stats,
    }


def replay_benchmark(
    trace_dir: Path, **kwargs
) -> Tuple[int, int, List[Dict[str, Any]]]:
    dirs: List[Path] = []
    if (trace_dir / "candidates.jsonl").exists():
        dirs = [trace_dir]
    else:
        dirs = sorted(
            d
            for d in trace_dir.iterdir()
            if d.is_dir() and (d / "candidates.jsonl").exists()
        )

    results = []
    solved = 0
    for d in dirs:
        r = replay_single(d, **kwargs)
        results.append(r)
        if r.get("policy_solved"):
            solved += 1
    return len(dirs), solved, results


def main():
    parser = argparse.ArgumentParser(
        description="QUARRY Offline Replay - reproduce paper results from traces"
    )
    parser.add_argument("--trace-dir", type=str, help="path to a benchmark trace directory")
    parser.add_argument("--all", action="store_true", help="replay all three benchmarks")
    parser.add_argument("--budget-b", type=int, default=1, help="max candidates per node (default: 1)")
    parser.add_argument("--max-depth", type=int, default=None, help="max recursion depth cutoff")
    parser.add_argument("--ranking-strategy", choices=["weighted", "random"], default="weighted")
    parser.add_argument("--ranking-aggregation", choices=["max", "mean", "sum"], default="max")
    parser.add_argument("--ranking-random-seed", type=int, default=0)
    parser.add_argument("--json", action="store_true", help="output JSON instead of table")
    args = parser.parse_args()

    if not args.trace_dir and not args.all:
        parser.error("specify --trace-dir or --all")

    kwargs = dict(
        budget_b=args.budget_b,
        max_depth=args.max_depth,
        ranking_strategy=args.ranking_strategy,
        ranking_aggregation=args.ranking_aggregation,
        ranking_random_seed=args.ranking_random_seed,
    )

    if args.all:
        dirs = DEFAULT_TRACE_DIRS
    else:
        dirs = [Path(args.trace_dir).expanduser().resolve()]

    all_results = []
    warnings: List[str] = []
    is_alt_policy = (
        args.ranking_aggregation != "max"
        or args.ranking_strategy != "weighted"
        or args.budget_b > 1
    )
    for td in dirs:
        if not td.exists():
            print(f"WARNING: {td} does not exist, skipping", file=sys.stderr)
            continue
        total, solved, results = replay_benchmark(td, **kwargs)
        bench_label = td.parent.name if td.name == "traces" else td.name
        missing_children = sum(int(r.get("missing_children", 0) or 0) for r in results)
        multi_valid = sum(int(r.get("nodes_multi_valid", 0) or 0) for r in results)
        multi_outcome = sum(int(r.get("nodes_multi_outcome", 0) or 0) for r in results)
        pw_nodes = sum(int(r.get("pairwise_usable_nodes", 0) or 0) for r in results)
        trace_is_dense = (multi_valid == 0) or (multi_outcome > 0)
        warning_msg = None
        if (not trace_is_dense) and (is_alt_policy or missing_children > 0):
            warning_msg = (
                f"{bench_label} uses sparse online traces "
                f"({multi_outcome}/{multi_valid} multi-candidate nodes have >=2 outcomes; "
                f"missing_children={missing_children}). "
                f"Counterfactual replay of alternative policies is one-sided on non-dense traces; "
                f"collect dense traces via `repro_tools/run_online_eval.py --online-top-b 8 --online-try-all-topb --trace` "
                f"for unbiased policy comparison."
            )
            warnings.append(warning_msg)
        entry = {
            "benchmark": bench_label,
            "total": total,
            "solved": solved,
            "missing_children": missing_children,
            "nodes_multi_valid": multi_valid,
            "nodes_multi_outcome": multi_outcome,
            "pairwise_usable_nodes": pw_nodes,
            "trace_is_dense": trace_is_dense,
            "results": results,
        }
        if warning_msg:
            entry["warning"] = warning_msg
        all_results.append(entry)

    if args.json:
        json.dump(all_results, sys.stdout, indent=2, ensure_ascii=False)
        print()
    else:
        print(
            f"\n{'Benchmark':<42} {'Total':>6} {'Solved':>7} {'Rate':>8} {'Missing':>8} {'DenseNodes':>12}"
        )
        print("-" * 88)
        for r in all_results:
            rate = f"{r['solved']/r['total']*100:.1f}%" if r["total"] else "N/A"
            dense_str = f"{r['nodes_multi_outcome']}/{r['nodes_multi_valid']}"
            print(
                f"{r['benchmark']:<42} {r['total']:>6} {r['solved']:>7} {rate:>8} "
                f"{r['missing_children']:>8} {dense_str:>12}"
            )
        print("-" * 88)
        total_all = sum(r["total"] for r in all_results)
        solved_all = sum(r["solved"] for r in all_results)
        missing_all = sum(r["missing_children"] for r in all_results)
        mv_all = sum(r["nodes_multi_valid"] for r in all_results)
        mo_all = sum(r["nodes_multi_outcome"] for r in all_results)
        rate_all = f"{solved_all/total_all*100:.1f}%" if total_all else "N/A"
        print(
            f"{'TOTAL':<42} {total_all:>6} {solved_all:>7} {rate_all:>8} "
            f"{missing_all:>8} {f'{mo_all}/{mv_all}':>12}"
        )
        print()
    for w in warnings:
        print(f"WARNING: {w}", file=sys.stderr)


if __name__ == "__main__":
    main()
