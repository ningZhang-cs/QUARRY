#!/usr/bin/env python3


from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import pickle
import re
import sys
import time
import typing as t

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.coq_serapy_util import LemmaLocation
from src.dataset import Example
from src.environment import Environment, EnvironmentConfig
from src.llm import Usage
from src.llm.gpt import OpenaiChatPromptConfig
from src.strategy.recursive_decomposition.models import Goal, RecursiveDecomposeConfig
from src.strategy.recursive_decomposition.runner import RecursiveDecomposeRunner


_DECL_BODY_RE = re.compile(
    r"^\s*(?:Lemma|Theorem|Corollary|Proposition|Fact|Remark|Example)\s+[A-Za-z_][A-Za-z0-9_']*\s*(.*?)\s*\.?\s*$",
    flags=re.DOTALL,
)


def canonical_lemma_body(stmt: str) -> str:

    s = re.sub(r"\(\*.*?\*\)", " ", stmt or "", flags=re.DOTALL).strip()
    m = _DECL_BODY_RE.match(s)
    body = m.group(1) if m else s
    return re.sub(r"\s+", " ", body).strip()


def candidate_signature(lemmas: t.List[t.Tuple[str, str]]) -> t.Tuple[str, ...]:
    return tuple(sorted(canonical_lemma_body(stmt) for stmt, _ in lemmas))


class OptimizedDenseTraceRunner(RecursiveDecomposeRunner):


    def __init__(self, *args, force_nonempty_decomp: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        if force_nonempty_decomp and self.decompose_template:
            tpl = self.decompose_template
            tpl = tpl.replace(
                "- Zero or more helper lemma blocks:",
                "- At least 1 and at most 3 helper lemma blocks:",
            )
            tpl = tpl.replace(
                "2. Prefer a direct proof (0 [LEMMA] blocks) if short; otherwise propose 1-4 genuinely simpler, true, Hammer-friendly helper lemmas with distinct `aux_` names.",
                "2. REQUIRED: Do NOT give a 0-lemma direct proof. Propose 1-3 genuinely simpler, true, Hammer-friendly helper lemmas with distinct `aux_` names and prove [TARGET] using them.",
            )
            assert "REQUIRED: Do NOT give a 0-lemma direct proof" in tpl
            self.decompose_template = tpl

    def collect_dense_trace(
        self,
        *,
        selective_depth2: bool = False,
        depth2_rollout: int = 4,
        max_candidates_eval: int = 8,
    ) -> t.Dict[str, t.Any]:
        t0 = time.monotonic()
        stats: t.Dict[str, t.Any] = {
            "example_name": self.example.name,
            "project_name": self.example.location.project_name,
            "coq_version": str(self.example.location.coq_version),
            "root_hammer_solved": False,
            "raw_valid_candidates": 0,
            "unique_nonempty_candidates": 0,
            "evaluated_candidates": 0,
            "winners": 0,
            "losers": 0,
            "aborted": 0,
            "pairwise_usable": False,
            "unique_sublemmas_tested": 0,
            "memo_hits": 0,
            "fail_fast_skips": 0,
            "depth2_triggered": 0,
            "llm_requests": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "elapsed_sec": 0.0,
        }

        main_goal = Goal(statement=self.example.proposition_command.strip(), depth=0)
        self.stack.push(main_goal)
        try:
            node_id = self._trace_log_node(main_goal)


            if self.config.enable_hammer:
                ok_root, proof_root = self._try_hammer(main_goal)
                if ok_root:
                    stats["root_hammer_solved"] = True
                    self._trace_log_simple_candidate(main_goal, proof_root, "hammer")
                    print(f"  ⚡ Root solved directly by Hammer (0 LLM calls), skipping.", flush=True)
                    return stats


            decomp = self._llm_decompose(main_goal)
            if not decomp:
                print(f"  ❌ No valid decompositions generated.", flush=True)
                return stats

            valid_candidates, _ = decomp
            stats["raw_valid_candidates"] = len(valid_candidates)


            seen_sigs: t.Dict[t.Tuple[str, ...], int] = {}
            unique_cands = []
            for cand in valid_candidates:
                lemmas, target_pair, response_idx, attempt_num = cand
                if not lemmas:


                    self._trace_log_candidate_outcome(
                        node_id=node_id,
                        response_idx=response_idx,
                        attempt_num=attempt_num,
                        cand_idx=0,
                        success=True,
                        try_all_topb=True,
                        note="zero_lemma_direct_valid",
                    )
                    continue
                sig = candidate_signature(lemmas)
                if sig in seen_sigs:
                    self._trace_log_candidate_outcome(
                        node_id=node_id,
                        response_idx=response_idx,
                        attempt_num=attempt_num,
                        cand_idx=0,
                        success=False,
                        try_all_topb=True,
                        note=f"aborted_duplicate_of_r{seen_sigs[sig]}",
                    )
                    continue
                seen_sigs[sig] = response_idx
                unique_cands.append(cand)

            unique_cands = unique_cands[:max_candidates_eval]
            stats["unique_nonempty_candidates"] = len(unique_cands)

            if len(unique_cands) < 2:
                print(
                    f"  ⏭️ Only {len(unique_cands)} unique non-empty valid candidate(s); "
                    f"skipping Stage 2 Hammer eval (cannot form pairwise pairs).",
                    flush=True,
                )
                return stats


            lemma_memo: t.Dict[str, t.Tuple[bool, str]] = {}
            eval_results: t.List[t.Dict[str, t.Any]] = []

            for cand_idx, (lemmas, target_pair, response_idx, attempt_num) in enumerate(unique_cands, 1):

                scored_lemmas = []
                for stmt, lproof in lemmas:
                    try:
                        dscore = float(self._difficulty_from_intros_state(stmt))
                    except Exception:
                        dscore = 0.0
                    scored_lemmas.append((dscore, stmt.strip(), lproof))
                scored_lemmas.sort(key=lambda x: x[0], reverse=True)

                failed_lemmas: t.List[t.Tuple[str, str]] = []
                aborted = False

                for idx_l, (_dscore, stmt, lproof) in enumerate(scored_lemmas):
                    if self._check_time_budget(reason=f"stage2:cand={cand_idx}:lemma={idx_l}"):
                        aborted = True
                        break

                    body_key = canonical_lemma_body(stmt)
                    if body_key in lemma_memo:
                        ok_l, method_l = lemma_memo[body_key]
                        stats["memo_hits"] += 1
                    else:
                        stats["unique_sublemmas_tested"] += 1
                        child_goal = Goal(statement=stmt, proof=lproof, depth=1)
                        ok_l = False
                        method_l = "failed"

                        if self.config.enable_hammer:
                            ok_h, _ = self._try_hammer(child_goal)
                            if ok_h:
                                ok_l = True
                                method_l = "hammer"

                        lemma_memo[body_key] = (ok_l, method_l)

                    if not ok_l:
                        failed_lemmas.append((stmt, lproof))
                        if not selective_depth2:

                            remaining = len(scored_lemmas) - (idx_l + 1)
                            stats["fail_fast_skips"] += remaining
                            break

                eval_results.append(
                    {
                        "cand_idx": cand_idx,
                        "response_idx": response_idx,
                        "attempt_num": attempt_num,
                        "lemmas": lemmas,
                        "failed_lemmas": failed_lemmas,
                        "success": (not aborted) and (len(failed_lemmas) == 0),
                        "aborted": aborted,
                        "note": (
                            "aborted_time_budget"
                            if aborted
                            else ("stage2_hammer_all_solved" if not failed_lemmas else "stage2_fail_fast_hammer_failed")
                        ),
                    }
                )


            has_winner = any(r["success"] for r in eval_results)
            if selective_depth2 and not has_winner:
                d2_memo: t.Dict[str, bool] = {}
                for r in eval_results:
                    if r["aborted"] or len(r["failed_lemmas"]) != 1:
                        continue
                    if self._check_time_budget(reason=f"depth2:cand={r['cand_idx']}"):
                        break
                    stmt, lproof = r["failed_lemmas"][0]
                    bkey = canonical_lemma_body(stmt)
                    if bkey in d2_memo:
                        ok_d2 = d2_memo[bkey]
                    else:
                        stats["depth2_triggered"] += 1
                        ok_d2 = self._solve_single_sublemma_depth2(
                            stmt, lemma_memo=lemma_memo, d2_rollout=depth2_rollout, stats=stats
                        )
                        d2_memo[bkey] = ok_d2
                    if ok_d2:
                        r["success"] = True
                        r["note"] = "stage2_selective_depth2_solved"


            for r in eval_results:
                stats["evaluated_candidates"] += 1
                if r["aborted"]:
                    stats["aborted"] += 1
                elif r["success"]:
                    stats["winners"] += 1
                else:
                    stats["losers"] += 1

                self._trace_log_candidate_outcome(
                    node_id=node_id,
                    response_idx=r["response_idx"],
                    attempt_num=r["attempt_num"],
                    cand_idx=r["cand_idx"],
                    success=bool(r["success"]),
                    try_all_topb=True,
                    note=r["note"],
                )

            stats["pairwise_usable"] = stats["winners"] > 0 and stats["losers"] > 0
            print(
                f"  📊 Done {self.example.name}: unique_valid={stats['unique_nonempty_candidates']}, "
                f"W={stats['winners']}, L={stats['losers']}, aborted={stats['aborted']}, "
                f"sublemmas_tested={stats['unique_sublemmas_tested']}, memo_hits={stats['memo_hits']}, "
                f"fail_fast_skips={stats['fail_fast_skips']}",
                flush=True,
            )
            return stats

        finally:
            stats["llm_requests"] = int(self.usage.num_requests)
            stats["prompt_tokens"] = int(self.usage.num_input_tokens)
            stats["completion_tokens"] = int(self.usage.num_output_tokens)
            stats["elapsed_sec"] = round(time.monotonic() - t0, 2)
            try:
                self.stack.pop()
            except Exception:
                pass
            self._teardown_verifier_coq()

    def _solve_single_sublemma_depth2(
        self,
        stmt: str,
        *,
        lemma_memo: t.Dict[str, t.Tuple[bool, str]],
        d2_rollout: int,
        stats: t.Dict[str, t.Any],
    ) -> bool:

        saved_rollout = self.config.rollout
        sub_goal = Goal(statement=stmt, depth=1)
        self.stack.push(sub_goal)
        try:
            self.config.rollout = d2_rollout
            self._trace_log_node(sub_goal)
            decomp = self._llm_decompose(sub_goal)
            if not decomp:
                return False
            cands, _ = decomp
            for lemmas, _target_pair, _ridx, _aidx in cands[:4]:
                if not lemmas:
                    return True
                all_ok = True
                for s2, _p2 in lemmas:
                    bk = canonical_lemma_body(s2)
                    if bk in lemma_memo:
                        ok2, _ = lemma_memo[bk]
                        stats["memo_hits"] += 1
                    else:
                        stats["unique_sublemmas_tested"] += 1
                        ok2, _ = self._try_hammer(Goal(statement=s2.strip(), depth=2))
                        lemma_memo[bk] = (ok2, "hammer_d2" if ok2 else "failed_d2")
                    if not ok2:
                        all_ok = False
                        break
                if all_ok:
                    return True
            return False
        finally:
            self.config.rollout = saved_rollout
            try:
                self.stack.pop()
            except Exception:
                pass


def run_collection(args: argparse.Namespace) -> None:
    with open(args.dataset_pkl, "rb") as f:
        dataset: t.List[Example] = pickle.load(f)

    if args.offset > 0:
        dataset = dataset[args.offset :]
    if args.max_examples > 0:
        dataset = dataset[: args.max_examples]

    trace_root = Path(args.trace_dir).expanduser().resolve()
    trace_root.mkdir(parents=True, exist_ok=True)
    summary_path = trace_root / "collection_summary.jsonl"

    print(
        f"[collect] dataset={args.dataset_pkl} ({len(dataset)} examples), "
        f"rollout={args.rollout}, hammer_timeout={args.hammer_timeout}s, "
        f"model={args.model}, trace_dir={trace_root}",
        flush=True,
    )

    totals = {
        "processed": 0,
        "skipped_resumed": 0,
        "root_hammer_solved": 0,
        "pairwise_usable": 0,
        "winners": 0,
        "losers": 0,
        "llm_requests": 0,
        "memo_hits": 0,
        "fail_fast_skips": 0,
    }

    for idx, ex in enumerate(dataset, 1):
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", ex.name)
        ex_dir = trace_root / safe_name
        done_file = ex_dir / "done.json"

        if args.resume and done_file.exists():
            totals["skipped_resumed"] += 1
            try:
                prev = json.loads(done_file.read_text(encoding="utf-8"))
                if prev.get("pairwise_usable"):
                    totals["pairwise_usable"] += 1
                if prev.get("root_hammer_solved"):
                    totals["root_hammer_solved"] += 1
            except Exception:
                pass
            print(f"[{idx}/{len(dataset)}] ⏭️ Resumed (already done): {ex.name}", flush=True)
            continue

        print(f"\n[{idx}/{len(dataset)}] === Collecting: {ex.name} (coq {ex.location.coq_version}) ===", flush=True)
        ex_dir.mkdir(parents=True, exist_ok=True)


        for fname in ("nodes.jsonl", "candidates.jsonl"):
            p = ex_dir / fname
            if p.exists():
                p.unlink()

        usage = Usage(name=ex.name)

        def _make_agent_and_env(
            proposition_command: str,
            hint: t.Optional[str],
            lemma_location: t.Optional[LemmaLocation],
            proof_prefix: t.Optional[str],
        ):
            env = Environment(
                proposition_command,
                lemma_location,
                proof_prefix,
                config=EnvironmentConfig(lemma_context="preceding-lemmas-only"),
            )
            return None, env

        cfg = RecursiveDecomposeConfig(
            max_recursion_depth=2 if args.selective_depth2 else 1,
            max_decomposition_attempts=1,
            rollout=args.rollout,
            max_requests_per_example=args.max_requests_per_example,
            max_minutes_per_example=args.max_minutes_per_example,
            enable_hammer=True,
            use_direct_proof_prompt=False,
            only_direct_proof=False,
            enable_refinement=False,
            max_refinement_attempts=0,
            hammer_timeout=args.hammer_timeout,
            model=args.model,
            temperature=1.0,
            enable_decomposition_difficulty_ranking=True,
            enable_llm_decomposition_ranking=False,
            difficulty_model_path=None,
            ranking_strategy="weighted",
            ranking_aggregation="max",
            online_top_b=args.rollout,
            online_try_all_topb=True,
            trace_enabled=True,
            trace_dir=str(ex_dir),
            trace_run_id=args.run_id,
            trace_write_intros_state=True,
        )

        try:
            runner = OptimizedDenseTraceRunner(
                example=ex,
                make_agent_and_environment=_make_agent_and_env,
                config=cfg,
                usage=usage,
                force_nonempty_decomp=bool(args.force_nonempty_decomp),
            )
            st = runner.collect_dense_trace(
                selective_depth2=args.selective_depth2,
                depth2_rollout=args.depth2_rollout,
                max_candidates_eval=args.rollout,
            )
        except Exception as e:
            import traceback
            print(f"  💥 Error on {ex.name}: {type(e).__name__}: {e}", flush=True)
            traceback.print_exc()
            st = {
                "example_name": ex.name,
                "error": f"{type(e).__name__}: {e}",
                "pairwise_usable": False,
            }

        done_file.write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding="utf-8")
        with open(summary_path, "a", encoding="utf-8") as sf:
            sf.write(json.dumps(st, ensure_ascii=False) + "\n")

        totals["processed"] += 1
        if st.get("root_hammer_solved"):
            totals["root_hammer_solved"] += 1
        if st.get("pairwise_usable"):
            totals["pairwise_usable"] += 1
        totals["winners"] += int(st.get("winners", 0))
        totals["losers"] += int(st.get("losers", 0))
        totals["llm_requests"] += int(st.get("llm_requests", 0))
        totals["memo_hits"] += int(st.get("memo_hits", 0))
        totals["fail_fast_skips"] += int(st.get("fail_fast_skips", 0))

        if args.target_pairwise_groups > 0 and totals["pairwise_usable"] >= args.target_pairwise_groups:
            print(
                f"\n🎯 Reached target_pairwise_groups={args.target_pairwise_groups}! Stopping early.",
                flush=True,
            )
            break

    print(f"\n=== Collection Totals ===\n{json.dumps(totals, indent=2)}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Optimized QUARRY dense-supervision trace collector")
    parser.add_argument("--dataset-pkl", default="repro_tools/data/coqgym_train_200.pkl")
    parser.add_argument("--trace-dir", default="repro_tools/traces/coqgym_train_200_dense")
    parser.add_argument("--model", default="openai/gpt-5.2")
    parser.add_argument("--rollout", type=int, default=8)
    parser.add_argument("--hammer-timeout", type=int, default=30)
    parser.add_argument("--max-examples", type=int, default=0)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--target-pairwise-groups", type=int, default=0)
    parser.add_argument("--max-requests-per-example", type=int, default=24)
    parser.add_argument("--max-minutes-per-example", type=float, default=6.0)
    parser.add_argument("--selective-depth2", action="store_true")
    parser.add_argument("--force-nonempty-decomp", action="store_true")
    parser.add_argument("--depth2-rollout", type=int, default=4)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--run-id", default="coqgym_train_200_dense")
    args = parser.parse_args()
    run_collection(args)


if __name__ == "__main__":
    main()
