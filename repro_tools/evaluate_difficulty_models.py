#!/usr/bin/env python3


from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import re
import sys
import typing as t

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.strategy.recursive_decomposition.weight_learning.mvp_learn_weights import (
    FEATURE_NAMES,
    extract_sublemma_features,
    score_sublemma_features,
)

ABORT_MARKERS = ("timeout", "time_budget", "budget_exhausted", "aborted", "cancelled", "skipped")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "")).strip()


def _is_aborted(orec: t.Dict[str, t.Any]) -> bool:
    if orec.get("aborted") is True:
        return True
    txt = f"{orec.get('status', '')} {orec.get('note', '')}".lower()
    return any(m in txt for m in ABORT_MARKERS)


def _extract_feat_dict(stmt: str, ist: t.Optional[t.Dict[str, t.Any]]) -> t.Dict[str, float]:
    return extract_sublemma_features(stmt, ist)


def _heuristic_sublemma_score(stmt: str, ist: t.Optional[t.Dict[str, t.Any]]) -> float:

    if not isinstance(ist, dict):
        return 100.0
    hyps = list(ist.get("hyps") or [])
    goal = str(ist.get("goal") or "")
    hyps_text = "\n".join(hyps)
    combined = f"{hyps_text}\n\n{goal}"
    num_hyps = len(hyps)
    goal_len = len(goal)
    hyp_total_len = sum(len(h) for h in hyps)
    exists_goal = len(re.findall(r"\bexists\b", goal)) + goal.count("∃")
    exists_hyps = len(re.findall(r"\bexists\b", hyps_text)) + hyps_text.count("∃")
    forall_left = len(re.findall(r"\bforall\b", goal)) + goal.count("∀")
    match_fix_let = len(re.findall(r"\b(?:match|fix|let)\b", combined))
    mapset_tokens = sum(
        len(re.findall(p, combined))
        for p in (r"\bM\.In\b", r"\bS\.In\b", r"\bMapsTo\b", r"\bfind\b", r"\bmem\b", r"\bsubset\b", r"\bdiff\b")
    )
    cmp_ops = (
        len(re.findall(r"(?<![<>])=(?![>])", combined))
        + len(re.findall(r"<(?!=)", combined))
        + len(re.findall(r"(?<!-)>(?!=)", combined))
        + combined.count("<=") + combined.count("≤")
        + combined.count(">=") + combined.count("≥")
        + combined.count("<>") + combined.count("≠")
    )
    logic_ops = sum(combined.count(x) for x in ("/\\", "∧", "\\/", "∨", "~", "¬", "->", "→"))
    g = goal.strip()
    is_contra = g == "False" or g.startswith("~") or ("-> False" in g)
    score = (
        2 * num_hyps
        + (goal_len // 80)
        + (hyp_total_len // 200)
        + 8 * exists_goal
        + 4 * exists_hyps
        + 3 * forall_left
        + 3 * match_fix_let
        + 2 * mapset_tokens
        + cmp_ops
        + logic_ops
    )
    if is_contra:
        score -= 5
    return float(max(int(score), 0))


def _score_sublemma_with_model(
    feats: t.Dict[str, float], model: t.Dict[str, t.Any]
) -> float:
    return score_sublemma_features(feats, model)


def _aggregate(vals: t.List[float], agg: str) -> float:
    if not vals:
        return 0.0
    if agg == "max":
        return float(max(vals))
    if agg == "mean":
        return float(sum(vals) / len(vals))
    if agg == "sum":
        return float(sum(vals))
    raise ValueError(f"Unknown agg: {agg}")


def load_eval_nodes(trace_dir: Path) -> t.List[t.Dict[str, t.Any]]:
    cand_files = sorted(trace_dir.expanduser().resolve().rglob("candidates.jsonl"))
    nodes: t.List[t.Dict[str, t.Any]] = []
    for cf in cand_files:
        cands_by_id: t.Dict[str, t.Dict[str, t.Any]] = {}
        outcomes_by_id: t.Dict[str, t.Dict[str, t.Any]] = {}
        by_node: t.Dict[str, t.List[t.Dict[str, t.Any]]] = {}
        order_idx = 0
        with open(cf, "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rec = json.loads(ln)
                except Exception:
                    continue
                rt = rec.get("record_type")
                if rt == "candidate" and rec.get("is_valid") is True:
                    cid = str(rec.get("candidate_id") or "")
                    if cid:
                        rec["_order"] = order_idx
                        order_idx += 1
                        cands_by_id[cid] = rec
                elif rt == "outcome":
                    cid = str(rec.get("candidate_id") or "")
                    if cid:
                        outcomes_by_id[cid] = rec

        for cid, crec in cands_by_id.items():
            orec = outcomes_by_id.get(cid)
            if orec is None or _is_aborted(orec):
                continue
            lemmas = [str(s).strip() for s in (crec.get("lemmas") or []) if str(s).strip()]
            if not lemmas:
                continue
            ist_map = {}
            for item in crec.get("lemma_intros_states") or []:
                st = _norm(str(item.get("statement") or ""))
                ist = item.get("intros_state")
                if st and isinstance(ist, dict):
                    ist_map[st] = ist
            sub_items = []
            for st in lemmas:
                ist = ist_map.get(_norm(st))
                sub_items.append((st, ist, _extract_feat_dict(st, ist)))

            nid = str(crec.get("node_id") or "")
            by_node.setdefault(nid, []).append(
                {
                    "candidate_id": cid,
                    "order": crec["_order"],
                    "success": bool(orec.get("success") is True),
                    "sub_items": sub_items,
                }
            )

        for nid, clist in by_node.items():
            if len(clist) < 2:
                continue
            clist.sort(key=lambda c: c["order"])
            has_pos = any(c["success"] for c in clist)
            has_neg = any(not c["success"] for c in clist)
            nodes.append(
                {
                    "example_name": cf.parent.name,
                    "node_id": nid,
                    "candidates": clist,
                    "has_pos": has_pos,
                    "has_neg": has_neg,
                    "is_pairwise": has_pos and has_neg,
                }
            )
    return nodes


def eval_policy(
    nodes: t.List[t.Dict[str, t.Any]],
    *,
    mode: str,
    model: t.Optional[t.Dict[str, t.Any]] = None,
    aggregation: str = "max",
    random_seeds: int = 50,
) -> t.Dict[str, t.Any]:
    pw_nodes = [n for n in nodes if n["is_pairwise"]]
    any_solved_nodes = [n for n in nodes if n["has_pos"]]

    def _run_once(rank_fn):
        top1_all = 0
        top1_pw = 0
        mrr_pw = 0.0
        pairs_ok = 0.0
        pairs_tot = 0
        for n in nodes:
            ordered = rank_fn(n["candidates"])
            if ordered[0]["success"]:
                top1_all += 1
            if n["is_pairwise"]:
                if ordered[0]["success"]:
                    top1_pw += 1
                for r, c in enumerate(ordered, 1):
                    if c["success"]:
                        mrr_pw += 1.0 / r
                        break

                for i, ci in enumerate(ordered):
                    for j in range(i + 1, len(ordered)):
                        cj = ordered[j]
                        if ci["success"] != cj["success"]:
                            pairs_tot += 1
                            if ci["success"] and not cj["success"]:
                                pairs_ok += 1.0
        return {
            "top1_all_solved": top1_all,
            "top1_all_rate": top1_all / max(1, len(nodes)),
            "top1_solvable_rate": top1_all / max(1, len(any_solved_nodes)),
            "top1_pw_solved": top1_pw,
            "top1_pw_rate": top1_pw / max(1, len(pw_nodes)),
            "pair_acc": pairs_ok / max(1, pairs_tot),
            "mrr_pw": mrr_pw / max(1, len(pw_nodes)),
            "num_nodes": len(nodes),
            "num_solvable_nodes": len(any_solved_nodes),
            "num_pw_nodes": len(pw_nodes),
            "num_pairs": pairs_tot,
        }

    if mode == "norank_order":
        return _run_once(lambda cs: list(cs))

    if mode == "random":
        runs = []
        for s in range(random_seeds):
            rng = random.Random(s)
            def _shuf(cs, _rng=rng):
                out = list(cs)
                _rng.shuffle(out)
                return out
            runs.append(_run_once(_shuf))
        return {
            k: round(float(np.mean([r[k] for r in runs])), 4) if isinstance(runs[0][k], float) else runs[0][k]
            for k in runs[0]
        }

    if mode == "heuristic":
        def _rank_heur(cs):
            scored = []
            for c in cs:
                diffs = [_heuristic_sublemma_score(st, ist) for st, ist, _ in c["sub_items"]]
                agg_v = _aggregate(diffs, aggregation)
                std_v = float(np.std(diffs)) if diffs else 0.0
                tot_v = float(sum(diffs))
                scored.append(((agg_v, std_v, tot_v, c["order"]), c))
            scored.sort(key=lambda x: x[0])
            return [c for _, c in scored]
        return _run_once(_rank_heur)

    if mode == "model":
        assert model is not None
        def _rank_mod(cs):
            scored = []
            for c in cs:
                diffs = [_score_sublemma_with_model(fd, model) for _, _, fd in c["sub_items"]]
                agg_v = _aggregate(diffs, aggregation)
                std_v = float(np.std(diffs)) if diffs else 0.0
                tot_v = float(sum(diffs))
                scored.append(((agg_v, std_v, tot_v, c["order"]), c))
            scored.sort(key=lambda x: x[0])
            return [c for _, c in scored]
        return _run_once(_rank_mod)

    raise ValueError(f"Unknown mode: {mode}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trace-dir", required=True)
    ap.add_argument("--model-spec", action="append", default=[], help="label=path.json[:agg]")
    ap.add_argument("--out-json", default="")
    args = ap.parse_args()

    nodes = load_eval_nodes(Path(args.trace_dir))
    print(f"[eval] loaded {len(nodes)} multi-candidate nodes ({sum(n['is_pairwise'] for n in nodes)} pairwise-usable, {sum(n['has_pos'] for n in nodes)} solvable)")

    results = {}
    results["QUARRY-NoRank (gen order)"] = eval_policy(nodes, mode="norank_order")
    results["Random (50-seed mean)"] = eval_policy(nodes, mode="random")
    results["Built-in Heuristic (max)"] = eval_policy(nodes, mode="heuristic", aggregation="max")

    for spec in args.model_spec:
        label, rest = spec.split("=", 1)
        if ":" in rest and rest.rsplit(":", 1)[1] in ("max", "mean", "sum"):
            mpath, agg = rest.rsplit(":", 1)
        else:
            mpath, agg = rest, "max"
        mobj = json.loads(Path(mpath).read_text(encoding="utf-8"))
        results[label] = eval_policy(nodes, mode="model", model=mobj, aggregation=agg)

    print(f"\n{'Policy':<34s} | {'Top1(All)':>10s} | {'Top1(PW)':>10s} | {'PairAcc':>8s} | {'MRR(PW)':>8s}")
    print("-" * 82)
    for label, m in results.items():
        print(
            f"{label:<34s} | "
            f"{m['top1_all_solved']:2d}/{m['num_nodes']:<2d} ({m['top1_all_rate']*100:4.1f}%) | "
            f"{m['top1_pw_solved']:2d}/{m['num_pw_nodes']:<2d} ({m['top1_pw_rate']*100:4.1f}%) | "
            f"{m['pair_acc']*100:6.2f}% | "
            f"{m['mrr_pw']:8.4f}"
        )

    if args.out_json:
        Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_json).write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
