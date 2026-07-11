import json
import math
import random
import typing as t
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .utils import DATASET_NAMES, DatasetName, RESULTS_DIR
from .recursive_decompose_eval import RecursiveDecomposeEval
from src.utils import set_run_uuid


DEFAULT_TUNE_FEATURES: t.List[str] = [

    "num_goals",
    "num_hyps",
    "goal_tok_count",
    "hyp_tok_count_total",
    "hyp_tok_count_max",
    "forall_left",
    "goal_arrow",
    "goal_logic_ops",
    "hyp_logic_ops_total",
    "match_fix_let",
    "cmp_ops",
    "is_contra_goal",


    "stmt_tok_count",
    "stmt_forall",
    "stmt_exists",
    "stmt_arrow",
    "stmt_logic_ops",
    "stmt_cmp_ops",
    "stmt_match_fix_let",
]


@dataclass(frozen=True)
class TuneBudget:


    subset_size: int = 5
    top_k: int = 3


@dataclass(frozen=True)
class TuneSearch:
    num_candidates: int = 10
    sigma: float = 0.6
    seed: int = 0
    clamp_min: float = 0.05
    clamp_max: float = 20.0


@dataclass(frozen=True)
class TuneResult:
    tuned_model_path: str
    best_weights: t.Dict[str, float]
    stage1_kept: t.List[t.Tuple[str, int]]
    stage2_ranked: t.List[t.Tuple[str, int]]


def _looks_like_json_path(s: str) -> bool:
    p = Path(s).expanduser()
    return p.suffix.lower() == ".json" or p.exists()


def _resolve_model_path(raw: str) -> t.Optional[str]:
    if not raw:
        return None
    p = Path(raw).expanduser()
    if p.exists():
        return str(p)

    repo_root = Path(__file__).resolve().parents[3]
    p2 = repo_root / p
    if p2.exists():
        return str(p2)
    return None


def resolve_difficulty_model_path(raw: t.Optional[str]) -> t.Optional[str]:

    if not raw:
        return None
    return _resolve_model_path(raw)


def _stable_sample_lemmas(
    dataset: t.Sequence, *, subset_size: int, seed: int
) -> t.List[str]:


    if subset_size <= 0:
        return []


    examples = sorted(dataset, key=lambda ex: ex.name)
    k = min(subset_size, len(examples))

    rng = random.Random(seed)
    chosen = rng.sample(examples, k=k)
    return [ex.location.lemma_name for ex in chosen]


def _write_linear_model_json(
    out_path: Path,
    *,
    feature_version: int,
    weights: t.Dict[str, float],
    intercept: float = 0.0,
    meta: t.Optional[t.Dict[str, t.Any]] = None,
) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload: t.Dict[str, t.Any] = {
        "feature_version": int(feature_version),
        "intercept": float(intercept),
        "weights": {k: float(v) for k, v in weights.items()},
    }
    if meta:
        payload.update(meta)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)


def _sample_candidate_weights(
    *,
    base: t.Dict[str, float],
    rng: random.Random,
    sigma: float,
    clamp_min: float,
    clamp_max: float,
) -> t.Dict[str, float]:
    out: t.Dict[str, float] = {}
    for k, v in base.items():


        dv = math.exp(rng.gauss(0.0, sigma))
        vv = float(v) * float(dv)
        vv = max(clamp_min, min(clamp_max, vv))
        out[k] = vv
    return out


def _eval_solved_count(
    *,
    dataset_name: DatasetName,
    lemma_context: str,
    enable_hammer: bool,
    max_depth: int,
    model: str,
    rollout: int,
    enable_refinement: bool,
    difficulty_model_path: t.Optional[str],
    lemmas: t.List[str],
    num_processes: int,
    uuid_hint: str,
) -> int:
    run_uuid = uuid4().hex
    set_run_uuid(run_uuid)

    eval_runner = RecursiveDecomposeEval(
        run_uuid,
        dataset_name,
        lemma_context,
        enable_hammer,
        max_depth,
        lemmas,
        model,
        rollout,
        False,
        enable_refinement,
        enable_llm_decomposition_ranking=True,
        difficulty_model_path=difficulty_model_path,
    )


    try:
        cfg_path = Path(eval_runner.directory_path) / "tuning_config.json"
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "uuid_hint": uuid_hint,
                    "dataset": dataset_name,
                    "lemmas": lemmas,
                    "lemma_context": lemma_context,
                    "enable_hammer": enable_hammer,
                    "max_depth": max_depth,
                    "model": model,
                    "rollout": rollout,
                    "enable_refinement": enable_refinement,
                    "difficulty_model_path": difficulty_model_path,
                },
                f,
                indent=2,
            )
    except Exception:
        pass

    eval_runner.run(num_processes)
    solved = sum(1 for proof in eval_runner.proofs.values() if proof is not None)
    return int(solved)


def tune_difficulty_model_on_dev(
    *,
    dev_dataset: DatasetName,
    lemma_context: str,
    enable_hammer: bool,
    max_depth: int,
    model: str,
    rollout: int,
    enable_refinement: bool,
    num_processes: int,
    feature_version: int = 4,
    features: t.Optional[t.Sequence[str]] = None,
    budget: TuneBudget = TuneBudget(),
    search: TuneSearch = TuneSearch(),
    out_dir: t.Optional[str] = None,
) -> TuneResult:


    if dev_dataset not in DATASET_NAMES:
        raise ValueError(f"Unknown dataset for tuning: {dev_dataset}")

    feat_list = list(features) if features is not None else list(DEFAULT_TUNE_FEATURES)
    if len(feat_list) == 0:
        raise ValueError("features must be non-empty")


    probe_uuid = uuid4().hex
    set_run_uuid(probe_uuid)
    probe_eval = RecursiveDecomposeEval(
        probe_uuid,
        dev_dataset,
        lemma_context,
        enable_hammer,
        max_depth,
        [],
        model,
        rollout,
        max_requests_per_example=None,
        use_direct_proof_prompt=False,
        enable_refinement=enable_refinement,
        enable_llm_decomposition_ranking=True,
        difficulty_model_path=None,
    )
    dev_examples = list(probe_eval.filtered_dataset)


    base_out_dir = Path(out_dir).expanduser() if out_dir else (RESULTS_DIR / "tuning")
    base_out_dir.mkdir(parents=True, exist_ok=True)
    run_dir = base_out_dir / f"pairwise_tuning_{dev_dataset}_{uuid4().hex}"
    (run_dir / "candidates").mkdir(parents=True, exist_ok=True)
    (run_dir / "runs").mkdir(parents=True, exist_ok=True)

    traces_path = run_dir / "traces.jsonl"
    epochs_path = run_dir / "epochs.jsonl"


    import os
    import contextlib

    from src.llm.usage import Usage
    from src.environment import Environment, EnvironmentConfig
    from src.agent.zero_shot_tool import ZeroShotToolAgent, ZeroShotToolAgentConfig
    from src.llm.gpt import OpenaiChatPromptConfig
    from src.strategy.recursive_decomposition.models import RecursiveDecomposeConfig
    from src.strategy.recursive_decomposition.runner import RecursiveDecomposeRunner
    from src.coq_serapy_util import Coq, CoqError
    from src.strategy.recursive_decomposition.weight_learning.mvp_learn_weights import (
        _features_from_hyps_goal,
        _features_from_statement,
        FEATURE_VERSION as WLEARN_FV,
    )

    if int(feature_version) != int(WLEARN_FV):

        pass


    def _normalize_stmt_key(stmt: str) -> str:
        return " ".join((stmt or "").split())

    def _rewrite_stmt_with_fresh_name(stmt: str, fresh_name: str) -> str:
        if not stmt:
            return stmt
        m = __import__("re").match(
            r"^\s*(Lemma|Theorem|Corollary|Proposition|Example|Remark)\s+([A-Za-z_][A-Za-z0-9_']*)",
            stmt,
            flags=__import__("re").DOTALL,
        )
        if not m:
            return stmt
        s, e = m.span(2)
        return stmt[:s] + fresh_name + stmt[e:]

    class _FeatureCache:
        def __init__(self):
            self._cache: t.Dict[str, t.List[float]] = {}
            self._intros_cache: t.Dict[str, t.Optional[t.Dict[str, t.Any]]] = {}
            self._fresh_counter = 0

        def _get_intros_state(self, *, lemma_location, stmt: str) -> t.Optional[t.Dict[str, t.Any]]:
            key = f"{lemma_location.project_name}|{lemma_location.file_name}|{_normalize_stmt_key(stmt)}"
            if key in self._intros_cache:
                return self._intros_cache[key]

            coq = Coq(lemma_location=lemma_location, proposition_command=None)
            try:
                self._fresh_counter += 1
                fresh_name = f"__ai4coq_pairwise_tmp__{self._fresh_counter}"

                stmt2 = _rewrite_stmt_with_fresh_name((stmt or "").strip(), fresh_name).strip()
                if not stmt2:
                    self._intros_cache[key] = None
                    return None
                if not stmt2.endswith("."):
                    stmt2 += "."

                script = "\n\n".join([stmt2, "Proof.", "repeat intro.", "Abort."])
                it = coq.run_code_iter(script)

                snapshot: t.Optional[t.Dict[str, t.Any]] = None
                while True:
                    cmd, _line, ctx = next(it)
                    if isinstance(ctx, CoqError):
                        snapshot = None
                        break
                    if (cmd or "").strip() == "repeat intro.":
                        pc = getattr(coq, "proof_context", None)
                        fg = []
                        try:
                            fg = list(getattr(pc, "fg_goals", []) or []) if pc is not None else []
                        except Exception:
                            fg = []

                        goals_txt: t.List[str] = []
                        for gobj in fg:
                            goals_txt.append(str(getattr(gobj, "goal", "") or ""))

                        if not fg:
                            snapshot = {"hyps": [], "goal": "", "num_goals": 0, "goals": []}
                        else:
                            obl = fg[0]
                            hyps = list(getattr(obl, "hypotheses", []) or [])
                            goal = str(getattr(obl, "goal", "") or "")
                            snapshot = {
                                "hyps": hyps,
                                "goal": goal,
                                "num_goals": int(len(fg)),
                                "goals": goals_txt,
                            }
                        break
            except StopIteration:
                pass
            except Exception:
                snapshot = None
            finally:
                try:
                    coq.teardown()
                except Exception:
                    pass

            self._intros_cache[key] = snapshot
            return snapshot

        def get_vec(self, *, lemma_location, stmt: str) -> t.List[float]:
            k = f"{lemma_location.project_name}|{lemma_location.file_name}|{_normalize_stmt_key(stmt)}"
            v = self._cache.get(k)
            if v is not None:
                return v

            feats: t.Dict[str, float] = {name: 0.0 for name in feat_list}


            feats.update(_features_from_statement(stmt))

            ist = self._get_intros_state(lemma_location=lemma_location, stmt=stmt)
            if ist is not None:
                hyps = t.cast(t.List[str], ist.get("hyps") or [])
                goal = str(ist.get("goal") or "")
                goals = t.cast(t.List[str], ist.get("goals") or [])
                num_goals_raw = int(ist.get("num_goals") or len(goals) or 1)
                num_goals = max(1, num_goals_raw)
                feats.update(_features_from_hyps_goal(hyps, goal, num_goals=num_goals, goals=goals))
            else:

                feats["num_goals"] = 1.0

            out = [float(feats.get(name, 0.0)) for name in feat_list]
            self._cache[k] = out
            return out

    feat_cache = _FeatureCache()


    d = len(feat_list)
    theta: t.List[float] = [1.0 for _ in range(d)]
    m1: t.List[float] = [0.0 for _ in range(d)]
    m2: t.List[float] = [0.0 for _ in range(d)]

    lr = 0.05
    beta1 = 0.9
    beta2 = 0.999
    eps = 1e-8
    margin = 1.0
    tau = 1.0

    def _clamp_theta() -> None:
        for i in range(d):
            theta[i] = max(float(search.clamp_min), min(float(search.clamp_max), float(theta[i])))

    def _dot(a: t.Sequence[float], b: t.Sequence[float]) -> float:
        return sum(float(x) * float(y) for x, y in zip(a, b))

    def _score_and_grad_for_sublemmas(*, lemma_location, sublemma_stmts: t.Sequence[str]) -> t.Tuple[float, t.List[float]]:

        if not sublemma_stmts:
            return 0.0, [0.0 for _ in range(d)]

        vecs = [feat_cache.get_vec(lemma_location=lemma_location, stmt=s) for s in sublemma_stmts]
        scores = [_dot(theta, v) for v in vecs]


        scaled = [s / tau for s in scores]
        mmax = max(scaled)
        exps = [math.exp(x - mmax) for x in scaled]
        z = sum(exps)
        if z <= 0:
            return 0.0, [0.0 for _ in range(d)]


        ps = [e / z for e in exps]
        smooth_max = tau * (mmax + math.log(z))
        score = -smooth_max


        grad = [0.0 for _ in range(d)]
        for p, v in zip(ps, vecs):
            for j in range(d):
                grad[j] -= float(p) * float(v[j])

        return float(score), grad

    def _adam_step(grad: t.Sequence[float], t_step: int) -> None:
        nonlocal theta, m1, m2
        for i in range(d):
            g = float(grad[i])
            m1[i] = beta1 * m1[i] + (1.0 - beta1) * g
            m2[i] = beta2 * m2[i] + (1.0 - beta2) * (g * g)

            m1h = m1[i] / (1.0 - (beta1 ** t_step))
            m2h = m2[i] / (1.0 - (beta2 ** t_step))
            theta[i] = float(theta[i]) - lr * m1h / (math.sqrt(m2h) + eps)
        _clamp_theta()


    def _run_one_example(
        *,
        example,
        difficulty_model_path: str,
        log_path: Path,
    ) -> t.Dict[str, t.Any]:
        usage = Usage(name=f"tune_{example.name}")

        def __make_agent_and_environment(proposition_command, hint, lemma_location, proof_prefix):
            agent = ZeroShotToolAgent(
                proposition_command,
                config=ZeroShotToolAgentConfig(
                    include_reasoning=True,
                    chat_config=OpenaiChatPromptConfig(model=model, temperature=0.7),
                ),
            )
            environment = Environment(
                proposition_command,
                lemma_location,
                proof_prefix,
                config=EnvironmentConfig(lemma_context=lemma_context),
            )
            return agent, environment

        cfg = RecursiveDecomposeConfig(
            max_recursion_depth=max_depth,
            max_decomposition_attempts=1,
            rollout=rollout,
            enable_hammer=enable_hammer,
            enable_refinement=enable_refinement,
            max_refinement_attempts=1,
            hammer_timeout=30,
            model=model,
            temperature=1.0,
            enable_decomposition_difficulty_ranking=True,
            difficulty_model_path=difficulty_model_path,
        )

        runner = RecursiveDecomposeRunner(
            example=example,
            make_agent_and_environment=__make_agent_and_environment,
            config=cfg,
            usage=usage,
        )


        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "w", encoding="utf-8") as f:
            with contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
                ok, _env = runner.run()

        goal_key = (example.proposition_command or "").strip()
        chosen_sublemmas: t.List[str] = []
        cand0 = None
        try:
            cand0 = runner.candidate_decompositions.get(0, {}).get(goal_key)
        except Exception:
            cand0 = None

        if cand0:
            lemmas, _target_pair, _ridx, _aidx = cand0[0]
            chosen_sublemmas = [stmt.strip() for stmt, _ in lemmas]

        progress = 0
        try:
            progress = len(getattr(runner.proven_context, "lemmas", []) or [])
        except Exception:
            progress = 0

        return {
            "success": bool(ok),
            "progress": int(progress),
            "chosen_sublemmas": chosen_sublemmas,
        }


    rng = random.Random(int(search.seed))
    replay: t.Dict[str, t.List[t.Dict[str, t.Any]]] = {}
    adam_step = 0


    (run_dir / "config.json").write_text(
        json.dumps(
            {
                "strategy": "pairwise_ranking_bootstrap",
                "dev_dataset": dev_dataset,
                "lemma_context": lemma_context,
                "enable_hammer": enable_hammer,
                "max_depth": max_depth,
                "model": model,
                "rollout": rollout,
                "enable_refinement": enable_refinement,
                "feature_version": int(feature_version),
                "features": feat_list,
                "budget": {"subset_size": budget.subset_size, "epochs": budget.top_k},
                "search": {
                    "num_candidates": search.num_candidates,
                    "sigma": search.sigma,
                    "seed": search.seed,
                    "clamp_min": search.clamp_min,
                    "clamp_max": search.clamp_max,
                },
                "optim": {"lr": lr, "margin": margin, "tau": tau},
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )

    def _theta_dict() -> t.Dict[str, float]:
        return {name: float(theta[i]) for i, name in enumerate(feat_list)}

    for epoch in range(int(budget.top_k)):

        subset_lemmas = _stable_sample_lemmas(
            dev_examples, subset_size=budget.subset_size, seed=int(search.seed) + 1009 * epoch
        )
        subset_examples = [ex for ex in dev_examples if ex.location.lemma_name in set(subset_lemmas)]


        candidate_weights: t.List[t.Dict[str, float]] = []
        candidate_paths: t.List[Path] = []

        base_theta = _theta_dict()
        candidate_weights.append(dict(base_theta))
        candidate_paths.append(run_dir / "candidates" / f"epoch{epoch}_cand0.json")

        for i in range(1, int(search.num_candidates)):
            w = _sample_candidate_weights(
                base=base_theta,
                rng=rng,
                sigma=float(search.sigma),
                clamp_min=float(search.clamp_min),
                clamp_max=float(search.clamp_max),
            )
            candidate_weights.append(w)
            candidate_paths.append(run_dir / "candidates" / f"epoch{epoch}_cand{i}.json")

        for p, w in zip(candidate_paths, candidate_weights):
            _write_linear_model_json(
                p,
                feature_version=feature_version,
                weights=w,
                intercept=0.0,
                meta={
                    "strategy": {
                        "objective": "pairwise_ranking_bootstrap",
                        "epoch": epoch,
                        "tuning": {
                            "dev_dataset": dev_dataset,
                            "subset_size": budget.subset_size,
                            "num_candidates": search.num_candidates,
                            "seed": search.seed,
                            "sigma": search.sigma,
                            "features": feat_list,
                        },
                    }
                },
            )


        per_cand_solved: t.List[t.Tuple[str, int]] = []

        with open(traces_path, "a", encoding="utf-8") as tf:
            for cand_idx, p in enumerate(candidate_paths):
                solved_cnt = 0
                for ex in subset_examples:
                    log_path = run_dir / "runs" / f"epoch{epoch}_cand{cand_idx}__{ex.name}.log"
                    res = _run_one_example(example=ex, difficulty_model_path=str(p), log_path=log_path)
                    solved = bool(res.get("success"))
                    if solved:
                        solved_cnt += 1

                    trace = {
                        "epoch": epoch,
                        "candidate_index": cand_idx,
                        "candidate_model_path": str(p),
                        "weights": candidate_weights[cand_idx],
                        "example_name": ex.name,
                        "lemma_name": ex.location.lemma_name,
                        "success": solved,
                        "progress": int(res.get("progress") or 0),
                        "chosen_sublemmas": res.get("chosen_sublemmas") or [],
                    }
                    tf.write(json.dumps(trace, ensure_ascii=False) + "\n")

                    replay.setdefault(ex.name, []).append(trace)

                per_cand_solved.append((str(p), int(solved_cnt)))


        def _quality(tr: t.Dict[str, t.Any]) -> t.Tuple[int, int]:
            return (1 if tr.get("success") else 0, int(tr.get("progress") or 0))


        pairs: t.List[t.Tuple[t.Dict[str, t.Any], t.Dict[str, t.Any]]] = []
        for ex_name, traces in replay.items():
            if not traces:
                continue


            best = None
            worst = None
            for tr in traces:
                if best is None or _quality(tr) > _quality(best):
                    best = tr
                if worst is None or _quality(tr) < _quality(worst):
                    worst = tr
            if best is not None and worst is not None and _quality(best) > _quality(worst):
                pairs.append((best, worst))

        local_steps = 50
        epoch_loss = 0.0
        epoch_pairs = 0

        for _ in range(local_steps):
            if not pairs:
                break

            grad = [0.0 for _ in range(d)]
            loss_sum = 0.0
            used = 0


            batch = pairs
            rng.shuffle(batch)
            batch = batch[: min(len(batch), 32)]

            for pos_tr, neg_tr in batch:

                ex_obj = next((ex for ex in dev_examples if ex.name == pos_tr["example_name"]), None)
                if ex_obj is None:
                    continue

                pos_sub = t.cast(t.List[str], pos_tr.get("chosen_sublemmas") or [])
                neg_sub = t.cast(t.List[str], neg_tr.get("chosen_sublemmas") or [])

                s_pos, g_pos = _score_and_grad_for_sublemmas(
                    lemma_location=ex_obj.location, sublemma_stmts=pos_sub
                )
                s_neg, g_neg = _score_and_grad_for_sublemmas(
                    lemma_location=ex_obj.location, sublemma_stmts=neg_sub
                )

                diff = s_pos - s_neg
                l = margin - diff
                if l > 0:
                    loss_sum += float(l)
                    for j in range(d):
                        grad[j] += (-float(g_pos[j]) + float(g_neg[j]))
                    used += 1

            if used > 0:
                for j in range(d):
                    grad[j] /= float(used)
                adam_step += 1
                _adam_step(grad, adam_step)
                epoch_loss += loss_sum / float(used)
                epoch_pairs += used


        per_cand_solved.sort(key=lambda x: x[1], reverse=True)
        best_cand = per_cand_solved[0]
        worst_cand = per_cand_solved[-1]

        with open(epochs_path, "a", encoding="utf-8") as ef:
            ef.write(
                json.dumps(
                    {
                        "epoch": epoch,
                        "subset_size": len(subset_examples),
                        "num_candidates": len(candidate_paths),
                        "num_pairwise_examples": len(pairs),
                        "avg_loss": float(epoch_loss / max(1, local_steps)),
                        "best_candidate": {"path": best_cand[0], "solved": best_cand[1]},
                        "worst_candidate": {"path": worst_cand[0], "solved": worst_cand[1]},
                        "theta": _theta_dict(),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )


    final_path = run_dir / f"tuned_pairwise_{dev_dataset}_{uuid4().hex}.json"
    _write_linear_model_json(
        final_path,
        feature_version=feature_version,
        weights=_theta_dict(),
        intercept=0.0,
        meta={
            "strategy": {
                "objective": "pairwise_ranking_bootstrap",
                "run_dir": str(run_dir),
                "traces": str(traces_path),
                "epochs": str(epochs_path),
            }
        },
    )


    baseline_path = run_dir / "candidates" / f"baseline_all_ones_{uuid4().hex}.json"
    _write_linear_model_json(
        baseline_path,
        feature_version=feature_version,
        weights={f: 1.0 for f in feat_list},
        intercept=0.0,
        meta={"strategy": {"objective": "pairwise_ranking_bootstrap", "baseline": True}},
    )

    baseline_full = _eval_solved_count(
        dataset_name=dev_dataset,
        lemma_context=lemma_context,
        enable_hammer=enable_hammer,
        max_depth=max_depth,
        model=model,
        rollout=rollout,
        enable_refinement=enable_refinement,
        difficulty_model_path=str(baseline_path),
        lemmas=[],
        num_processes=num_processes,
        uuid_hint="pairwise_baseline_full",
    )
    tuned_full = _eval_solved_count(
        dataset_name=dev_dataset,
        lemma_context=lemma_context,
        enable_hammer=enable_hammer,
        max_depth=max_depth,
        model=model,
        rollout=rollout,
        enable_refinement=enable_refinement,
        difficulty_model_path=str(final_path),
        lemmas=[],
        num_processes=num_processes,
        uuid_hint="pairwise_tuned_full",
    )


    stage1_kept: t.List[t.Tuple[str, int]] = []
    try:

        per_model: t.Dict[str, int] = {}
        for line in traces_path.read_text(encoding="utf-8").splitlines():
            obj = json.loads(line)
            mp = str(obj.get("candidate_model_path"))
            if obj.get("success"):
                per_model[mp] = per_model.get(mp, 0) + 1
        stage1_kept = sorted(per_model.items(), key=lambda x: x[1], reverse=True)[: max(1, int(budget.top_k))]
    except Exception:
        stage1_kept = []

    stage2_ranked = [
        (str(baseline_path), int(baseline_full)),
        (str(final_path), int(tuned_full)),
    ]

    return TuneResult(
        tuned_model_path=str(final_path),
        best_weights=_theta_dict(),
        stage1_kept=stage1_kept,
        stage2_ranked=stage2_ranked,
    )
