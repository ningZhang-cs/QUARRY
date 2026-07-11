import argparse
import json
import math
from pathlib import Path
import random
import re
import typing as t


FEATURE_VERSION = 4

FEATURE_NAMES: t.List[str] = [
    "num_goals",
    "num_hyps",
    "goal_len",
    "goal_tok_count",
    "hyp_total_len",
    "hyp_len_avg",
    "hyp_len_max",
    "hyp_tok_count_total",
    "hyp_tok_count_max",
    "goals_total_len",
    "goals_max_len",
    "forall_left",
    "goal_arrow",
    "goal_logic_ops",
    "hyp_logic_ops_total",
    "mapset_tokens",
    "cmp_ops",
    "match_fix_let",
    "is_contra_goal",
    "stmt_len",
    "stmt_tok_count",
    "stmt_forall",
    "stmt_exists",
    "stmt_arrow",
    "stmt_logic_ops",
    "stmt_cmp_ops",
    "stmt_match_fix_let",
    "stmt_is_eq_goal",
]

INTROS_FEATURES: t.List[str] = FEATURE_NAMES[:19]
STMT_FEATURES: t.List[str] = FEATURE_NAMES[19:]

ABORT_MARKERS = (
    "timeout",
    "time_budget",
    "budget_exhausted",
    "aborted",
    "cancelled",
    "skipped",
)


def sigmoid(x: float) -> float:
    if x >= 0.0:
        if x > 500.0:
            return 1.0
        return 1.0 / (1.0 + math.exp(-x))
    if x < -500.0:
        return 0.0
    ex = math.exp(x)
    return ex / (1.0 + ex)


def _normalize_stmt_key(stmt: str) -> str:
    return re.sub(r"\s+", " ", (stmt or "")).strip()


def _count_re(pattern: str, text: str) -> int:
    if not text:
        return 0
    return len(re.findall(pattern, text))


def _count_any(
    text: str, *, patterns: t.Sequence[str] = (), literals: t.Sequence[str] = ()
) -> int:
    if not text:
        return 0
    cnt = 0
    for lit in literals:
        if lit:
            cnt += text.count(lit)
    for pat in patterns:
        if pat:
            cnt += len(re.findall(pat, text))
    return cnt


def _token_count(text: str) -> int:
    if not text:
        return 0
    toks = re.findall(
        r"[A-Za-z_][A-Za-z0-9_']*|[∀∃→∧∨¬]|<=|>=|<>|->|/\\|\\/|\S", text
    )
    return len(toks)


def _features_from_hyps_goal(
    hyps: t.List[str],
    goal: str,
    *,
    num_goals: int = 1,
    goals: t.Optional[t.List[str]] = None,
) -> t.Dict[str, float]:
    hyps = list(hyps or [])
    goal = str(goal or "")
    goals = list(goals or [])

    hyps_text = "\n".join(hyps)
    combined_text = f"{hyps_text}\n\n{goal}"

    num_hyps = len(hyps)
    hyp_total_len = sum(len(h) for h in hyps)
    hyp_len_max = max([len(h) for h in hyps], default=0)
    hyp_len_avg = float(hyp_total_len) / float(max(1, num_hyps))

    goal_len = len(goal)
    goal_tok_count = _token_count(goal)

    hyp_tok_counts = [_token_count(h) for h in hyps]
    hyp_tok_count_total = sum(hyp_tok_counts)
    hyp_tok_count_max = max(hyp_tok_counts, default=0)

    if goals:
        goals_total_len = sum(len(g) for g in goals)
        goals_max_len = max([len(g) for g in goals], default=0)
    else:
        goals_total_len = goal_len
        goals_max_len = goal_len

    forall_left = _count_any(goal, patterns=[r"\bforall\b(?!\s+_)"], literals=["∀"])
    goal_arrow = _count_any(goal, patterns=[r"\bforall\s+_\s*:"], literals=["->", "→"])

    logic_patterns = [r"\b(?:and|or|not|iff|ex|exists)\b"]
    logic_literals = ["/\\", "∧", "\\/", "∨", "~", "¬", "<->", "↔", "∃"]
    goal_logic_ops = _count_any(goal, patterns=logic_patterns, literals=logic_literals)
    hyp_logic_ops_total = _count_any(
        hyps_text, patterns=logic_patterns, literals=logic_literals
    )

    match_fix_let = _count_any(
        combined_text,
        patterns=[r"\bmatch\b", r"\bfix\b", r"\blet\b"],
        literals=[],
    )

    eq_count = _count_re(r"(?<![<>:])=(?![>])", combined_text) + _count_re(
        r"\b(?:Logic\.)?eq\b", combined_text
    )
    lt_count = _count_re(r"<(?![=>])", combined_text) + _count_re(
        r"\b(?:(?:Nat|Pos|N|Z)\.)?lt\b|\bRlt\b", combined_text
    )
    gt_count = _count_re(r"(?<![-=])>(?!=)", combined_text) + _count_re(
        r"\b(?:(?:Nat|Pos|N|Z)\.)?gt\b|\bRgt\b", combined_text
    )
    le_count = _count_any(
        combined_text,
        patterns=[r"\b(?:(?:Nat|Pos|N|Z)\.)?le\b|\bRle\b"],
        literals=["<=", "≤"],
    )
    ge_count = _count_any(
        combined_text,
        patterns=[r"\b(?:(?:Nat|Pos|N|Z)\.)?ge\b|\bRge\b"],
        literals=[">=", "≥"],
    )
    ne_count = _count_any(combined_text, literals=["<>", "≠"])
    cmp_ops = eq_count + lt_count + gt_count + le_count + ge_count + ne_count

    mapset_tokens = 0
    for pat in [
        r"\bM\.In\b",
        r"\bS\.In\b",
        r"\bMapsTo\b",
        r"\bfind\b",
        r"\bmem\b",
        r"\bsubset\b",
        r"\bdiff\b",
    ]:
        mapset_tokens += _count_re(pat, combined_text)

    g = goal.strip()
    is_contra_goal = (
        g == "False"
        or g.startswith("~")
        or g.startswith("¬")
        or bool(re.match(r"^not(?:\s|\()", g))
        or ("-> False" in g)
        or ("→ False" in g)
        or bool(re.search(r"\bforall\s+_\s*:[^,]*,\s*False\b", g))
    )

    return {
        "num_goals": float(num_goals),
        "num_hyps": float(num_hyps),
        "goal_len": float(goal_len),
        "goal_tok_count": float(goal_tok_count),
        "hyp_total_len": float(hyp_total_len),
        "hyp_len_avg": float(hyp_len_avg),
        "hyp_len_max": float(hyp_len_max),
        "hyp_tok_count_total": float(hyp_tok_count_total),
        "hyp_tok_count_max": float(hyp_tok_count_max),
        "goals_total_len": float(goals_total_len),
        "goals_max_len": float(goals_max_len),
        "forall_left": float(forall_left),
        "goal_arrow": float(goal_arrow),
        "goal_logic_ops": float(goal_logic_ops),
        "hyp_logic_ops_total": float(hyp_logic_ops_total),
        "match_fix_let": float(match_fix_let),
        "mapset_tokens": float(mapset_tokens),
        "cmp_ops": float(cmp_ops),
        "is_contra_goal": float(1.0 if is_contra_goal else 0.0),
    }


def _features_from_statement(stmt: str) -> t.Dict[str, float]:
    s = (stmt or "").strip()
    if s.endswith("."):
        s = s[:-1]

    stmt_len = len(s)
    stmt_tok_count = _token_count(s)

    stmt_forall = _count_any(s, patterns=[r"\bforall\b(?!\s+_)"], literals=["∀"])
    stmt_exists = _count_any(s, patterns=[r"\b(?:exists|ex)\b"], literals=["∃"])
    stmt_arrow = _count_any(s, patterns=[r"\bforall\s+_\s*:"], literals=["->", "→"])

    stmt_logic_ops = _count_any(
        s,
        patterns=[r"\b(?:and|or|not|iff)\b"],
        literals=["/\\", "∧", "\\/", "∨", "~", "¬", "<->", "↔"],
    )

    stmt_match_fix_let = _count_any(
        s, patterns=[r"\bmatch\b", r"\bfix\b", r"\blet\b"], literals=[]
    )

    eq_count = _count_re(r"(?<![<>:])=(?![>])", s) + _count_re(
        r"\b(?:Logic\.)?eq\b", s
    )
    lt_count = _count_re(r"<(?![=>])", s) + _count_re(
        r"\b(?:(?:Nat|Pos|N|Z)\.)?lt\b|\bRlt\b", s
    )
    gt_count = _count_re(r"(?<![-=])>(?!=)", s) + _count_re(
        r"\b(?:(?:Nat|Pos|N|Z)\.)?gt\b|\bRgt\b", s
    )
    le_count = _count_any(
        s,
        patterns=[r"\b(?:(?:Nat|Pos|N|Z)\.)?le\b|\bRle\b"],
        literals=["<=", "≤"],
    )
    ge_count = _count_any(
        s,
        patterns=[r"\b(?:(?:Nat|Pos|N|Z)\.)?ge\b|\bRge\b"],
        literals=[">=", "≥"],
    )
    ne_count = _count_any(s, literals=["<>", "≠"])
    stmt_cmp_ops = eq_count + lt_count + gt_count + le_count + ge_count + ne_count
    stmt_is_eq_goal = 1.0 if (eq_count > 0 or ne_count > 0) else 0.0

    return {
        "stmt_len": float(stmt_len),
        "stmt_tok_count": float(stmt_tok_count),
        "stmt_forall": float(stmt_forall),
        "stmt_exists": float(stmt_exists),
        "stmt_arrow": float(stmt_arrow),
        "stmt_logic_ops": float(stmt_logic_ops),
        "stmt_cmp_ops": float(stmt_cmp_ops),
        "stmt_match_fix_let": float(stmt_match_fix_let),
        "stmt_is_eq_goal": float(stmt_is_eq_goal),
    }


def extract_sublemma_features(
    stmt: str, intros_state: t.Optional[t.Dict[str, t.Any]]
) -> t.Dict[str, float]:
    feats: t.Dict[str, float] = {k: 0.0 for k in FEATURE_NAMES}
    if isinstance(intros_state, dict):
        hyps = list(intros_state.get("hyps") or [])
        goal = str(intros_state.get("goal") or "")
        goals = list(intros_state.get("goals") or [])
        num_goals = max(1, int(intros_state.get("num_goals") or len(goals) or 1))
        feats.update(
            _features_from_hyps_goal(
                hyps,
                goal,
                num_goals=num_goals,
                goals=goals,
            )
        )
    else:
        feats["num_goals"] = 1.0
    feats.update(_features_from_statement(stmt))
    return feats


def score_sublemma_features(
    feats: t.Dict[str, float], model: t.Dict[str, t.Any]
) -> float:
    weights = t.cast(t.Dict[str, t.Any], model.get("weights") or {})
    score = float(model.get("intercept") or 0.0)
    for fname, w in weights.items():
        try:
            ww = float(w)
        except Exception:
            continue
        name = str(fname)
        if "*" in name:
            x = 1.0
            for part in name.split("*"):
                x *= float(feats.get(part, 0.0))
        else:
            x = float(feats.get(name, 0.0))
        score += ww * x
    return sigmoid(score)


def _resolve_feature_subset(subset: str) -> t.List[str]:
    s = subset.strip().lower()
    if s in ("all", "full", "28"):
        return list(FEATURE_NAMES)
    if s in ("intros", "intros_only", "19"):
        return list(INTROS_FEATURES)
    if s in ("stmt", "stmt_only", "statement", "9"):
        return list(STMT_FEATURES)
    chosen = [x.strip() for x in subset.split(",") if x.strip()]
    unknown = [x for x in chosen if x not in FEATURE_NAMES]
    if unknown:
        raise ValueError(f"Unknown feature names: {unknown}")
    return chosen


def _is_aborted_outcome(rec: t.Dict[str, t.Any]) -> bool:
    if rec.get("aborted") is True:
        return True
    status = str(rec.get("status") or "").lower()
    if any(m in status for m in ABORT_MARKERS):
        return True
    note = str(rec.get("note") or "").lower()
    if any(m in note for m in ABORT_MARKERS):
        return True
    return False


def load_trace_groups(
    trace_roots: t.List[Path],
    feature_names: t.List[str],
    *,
    allow_zero_lemma_candidates: bool = False,
) -> t.Tuple[t.List[t.Dict[str, t.Any]], t.Dict[str, int]]:
    cand_files: t.List[Path] = []
    for root in trace_roots:
        root = root.expanduser().resolve()
        if (root / "candidates.jsonl").exists():
            cand_files.append(root / "candidates.jsonl")
        else:
            cand_files.extend(sorted(root.rglob("candidates.jsonl")))
    cand_files = sorted(set(cand_files))

    stats = {
        "trace_files": len(cand_files),
        "raw_candidates": 0,
        "valid_candidates": 0,
        "skipped_aborted_outcomes": 0,
        "skipped_zero_lemma": 0,
        "missing_intros_lemmas": 0,
        "total_lemmas_in_groups": 0,
    }

    nodes: t.Dict[t.Tuple[str, str], t.List[t.Dict[str, t.Any]]] = {}

    for cand_path in cand_files:
        cand_by_id: t.Dict[str, t.Dict[str, t.Any]] = {}
        outcome_by_id: t.Dict[str, t.Dict[str, t.Any]] = {}
        node_intros_by_stmt: t.Dict[str, t.Dict[str, t.Any]] = {}

        nodes_path = cand_path.parent / "nodes.jsonl"
        if nodes_path.exists():
            with open(nodes_path, "r", encoding="utf-8") as nf:
                for ln in nf:
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        nrec = json.loads(ln)
                    except Exception:
                        continue
                    st = _normalize_stmt_key(str(nrec.get("goal_statement") or ""))
                    ist = nrec.get("intros_state")
                    if st and isinstance(ist, dict):
                        node_intros_by_stmt[st] = ist

        with open(cand_path, "r", encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rec = json.loads(ln)
                except Exception:
                    continue
                rtype = str(rec.get("record_type") or "")
                if rtype == "candidate":
                    stats["raw_candidates"] += 1
                    if rec.get("is_valid") is not True:
                        continue
                    cid = str(rec.get("candidate_id") or "")
                    if cid:
                        stats["valid_candidates"] += 1
                        cand_by_id[cid] = rec
                elif rtype == "outcome":
                    cid = str(rec.get("candidate_id") or "")
                    if cid:
                        outcome_by_id[cid] = rec

        for cid, crec in cand_by_id.items():
            orec = outcome_by_id.get(cid)
            if orec is None:
                continue
            if _is_aborted_outcome(orec):
                stats["skipped_aborted_outcomes"] += 1
                continue

            lemmas = [
                str(s).strip() for s in (crec.get("lemmas") or []) if str(s).strip()
            ]
            if not lemmas and not allow_zero_lemma_candidates:
                stats["skipped_zero_lemma"] += 1
                continue

            ist_map: t.Dict[str, t.Dict[str, t.Any]] = {}
            for item in crec.get("lemma_intros_states") or []:
                st = _normalize_stmt_key(str(item.get("statement") or ""))
                ist = item.get("intros_state")
                if st and isinstance(ist, dict):
                    ist_map[st] = ist

            rows: t.List[t.List[float]] = []
            for st in lemmas:
                key = _normalize_stmt_key(st)
                ist = ist_map.get(key) or node_intros_by_stmt.get(key)
                if ist is None:
                    stats["missing_intros_lemmas"] += 1
                fdict = extract_sublemma_features(st, ist)
                rows.append([float(fdict.get(k, 0.0)) for k in feature_names])

            ex_name = str(crec.get("example_name") or cand_path.parent.name)
            nid = str(crec.get("node_id") or "")
            proj_name = str(crec.get("project_name") or ex_name.split("-")[0])

            nodes.setdefault((ex_name, nid), []).append(
                {
                    "candidate_id": cid,
                    "X": rows,
                    "success": bool(orec.get("success") is True),
                    "project_name": proj_name,
                }
            )

    groups: t.List[t.Dict[str, t.Any]] = []
    for (ex_name, nid), cands in sorted(nodes.items()):
        pos = [i for i, c in enumerate(cands) if c["success"]]
        neg = [i for i, c in enumerate(cands) if not c["success"]]
        if not pos or not neg:
            continue
        proj_name = cands[0]["project_name"]
        for c in cands:
            stats["total_lemmas_in_groups"] += len(c["X"])
        groups.append(
            {
                "example_name": ex_name,
                "project_name": proj_name,
                "node_id": nid,
                "candidates": cands,
                "pos_indices": pos,
                "neg_indices": neg,
            }
        )
    return groups, stats


def _fit_scaler(
    groups: t.List[t.Dict[str, t.Any]], d: int, min_nonzero: int = 0
) -> t.Tuple[t.List[float], t.List[float], t.List[float]]:
    rows: t.List[t.List[float]] = []
    for g in groups:
        for c in g["candidates"]:
            rows.extend(c["X"])
    n = len(rows)
    if n == 0:
        return [0.0] * d, [1.0] * d, [0.0] * d

    mu = [sum(r[j] for r in rows) / n for j in range(d)]
    denom = max(1, n - 1)
    raw_std = [
        math.sqrt(sum((r[j] - mu[j]) ** 2 for r in rows) / denom) if n > 1 else 0.0
        for j in range(d)
    ]
    active: t.List[float] = []
    std: t.List[float] = []
    mu_out: t.List[float] = []
    for j in range(d):
        is_act = raw_std[j] > 1e-12
        if is_act and min_nonzero > 0:
            nz = sum(1 for r in rows if abs(r[j]) > 1e-12)
            is_act = nz >= int(min_nonzero)
        active.append(1.0 if is_act else 0.0)
        std.append(raw_std[j] if is_act else 1.0)
        mu_out.append(mu[j] if is_act else 0.0)
    return mu_out, std, active


def _agg_linear_and_grad(
    x_std: t.List[t.List[float]],
    theta: t.List[float],
    beta: float,
    aggregation: str,
) -> t.Tuple[float, t.List[float], float]:
    m = len(x_std)
    d = len(theta)
    if m == 0:
        return 0.0, [0.0] * d, 0.0

    scores = [
        sum(row[j] * theta[j] for j in range(d)) + beta for row in x_std
    ]

    if aggregation == "max":
        mx = max(scores)
        tied = [i for i, sv in enumerate(scores) if abs(sv - mx) <= 1e-12]
        inv = 1.0 / len(tied)
        grad = [0.0] * d
        for idx in tied:
            row = x_std[idx]
            for j in range(d):
                grad[j] += row[j] * inv
        return mx, grad, 1.0

    if aggregation == "mean":
        inv = 1.0 / m
        grad = [sum(x_std[i][j] for i in range(m)) * inv for j in range(d)]
        return sum(scores) * inv, grad, 1.0

    if aggregation == "sum":
        grad = [sum(x_std[i][j] for i in range(m)) for j in range(d)]
        return sum(scores), grad, float(m)

    raise ValueError(f"Unsupported aggregation: {aggregation}")


def _aggregate_calibrated(
    raw_rows: t.List[t.List[float]],
    w_orig: t.List[float],
    intercept_orig: float,
    aggregation: str,
) -> float:
    if not raw_rows:
        return 0.0
    d = len(w_orig)
    vals = [
        sigmoid(sum(row[j] * w_orig[j] for j in range(d)) + intercept_orig)
        for row in raw_rows
    ]
    if aggregation == "mean":
        return sum(vals) / len(vals)
    if aggregation == "sum":
        return sum(vals)
    return max(vals)


def evaluate_groups(
    groups: t.List[t.Dict[str, t.Any]],
    theta: t.List[float],
    beta: float,
    mu: t.List[float],
    std: t.List[float],
    aggregation: str,
) -> t.Dict[str, float]:
    if not groups:
        return {
            "num_groups": 0,
            "num_pairs": 0,
            "pair_acc": float("nan"),
            "top1_success": float("nan"),
            "mrr": float("nan"),
        }

    d = len(theta)
    w_orig = [theta[j] / std[j] for j in range(d)]
    intercept_orig = float(beta - sum((mu[j] / std[j]) * theta[j] for j in range(d)))

    pairs_ok = 0.0
    pairs_tot = 0
    top1_ok = 0
    mrr_sum = 0.0

    for g in groups:
        scored: t.List[t.Tuple[float, bool]] = []
        for c in g["candidates"]:
            sc = _aggregate_calibrated(c["X"], w_orig, intercept_orig, aggregation)
            scored.append((sc, bool(c["success"])))

        for pi in g["pos_indices"]:
            for ni in g["neg_indices"]:
                pairs_tot += 1
                if scored[pi][0] < scored[ni][0]:
                    pairs_ok += 1.0
                elif scored[pi][0] == scored[ni][0]:
                    pairs_ok += 0.5

        ordered = sorted(scored, key=lambda x: x[0])
        if ordered[0][1]:
            top1_ok += 1
        for rank, (_, ok) in enumerate(ordered, 1):
            if ok:
                mrr_sum += 1.0 / rank
                break

    return {
        "num_groups": len(groups),
        "num_pairs": pairs_tot,
        "pair_acc": float(pairs_ok / max(1, pairs_tot)),
        "top1_success": float(top1_ok / len(groups)),
        "mrr": float(mrr_sum / len(groups)),
    }


def fit_paper_algorithm2(
    train_groups: t.List[t.Dict[str, t.Any]],
    d: int,
    *,
    aggregation: str = "max",
    margin: float = 1.0,
    l2: float = 1e-2,
    lr: float = 0.05,
    steps: int = 1500,
    node_weighting: str = "none",
    restarts: int = 3,
    min_nonzero: int = 3,
    seed: int = 0,
) -> t.Tuple[t.List[float], float, t.List[float], t.List[float], float]:
    mu, std, active = _fit_scaler(train_groups, d, min_nonzero=min_nonzero)

    std_groups: t.List[
        t.Tuple[t.List[t.List[t.List[float]]], t.List[t.Tuple[int, int]], float]
    ] = []
    for g in train_groups:
        std_cands: t.List[t.List[t.List[float]]] = []
        for c in g["candidates"]:
            std_rows = [
                [((row[j] - mu[j]) / std[j]) * active[j] for j in range(d)]
                for row in c["X"]
            ]
            std_cands.append(std_rows)
        pairs = [(pi, ni) for pi in g["pos_indices"] for ni in g["neg_indices"]]
        weight = (
            (1.0 / len(pairs))
            if (node_weighting == "equal_node" and pairs)
            else 1.0
        )
        std_groups.append((std_cands, pairs, weight))

    rng = random.Random(seed)
    best_loss = float("inf")
    best_theta = [0.0] * d
    best_beta = 0.0

    n_restarts = 1 if aggregation in ("mean", "sum") else max(1, restarts)
    b1, b2, eps = 0.9, 0.999, 1e-8

    for r_idx in range(n_restarts):
        if r_idx == 0:
            theta = [0.0] * d
        else:
            theta = [rng.gauss(0.0, 0.05) * active[j] for j in range(d)]
        beta = 0.0

        m_t = [0.0] * d
        v_t = [0.0] * d
        m_b = 0.0
        v_b = 0.0

        local_best_loss = float("inf")
        local_best_theta = list(theta)
        local_best_beta = beta

        for step in range(1, steps + 1):
            loss = float(l2 * sum(tv * tv for tv in theta))
            g_theta = [2.0 * l2 * tv for tv in theta]
            g_beta = 0.0

            for std_cands, pairs, nw in std_groups:
                cache = [
                    _agg_linear_and_grad(xs, theta, beta, aggregation)
                    for xs in std_cands
                ]
                for pi, ni in pairs:
                    s_pos, gt_pos, gb_pos = cache[pi]
                    s_neg, gt_neg, gb_neg = cache[ni]
                    hinge = margin - (s_neg - s_pos)
                    if hinge > 0.0:
                        loss += nw * hinge * hinge
                        coef = 2.0 * nw * hinge
                        for j in range(d):
                            g_theta[j] += coef * (gt_pos[j] - gt_neg[j])
                        g_beta += coef * (gb_pos - gb_neg)

            if loss < local_best_loss:
                local_best_loss = loss
                local_best_theta = list(theta)
                local_best_beta = float(beta)

            cur_lr = (
                lr
                * 0.5
                * (1.0 + math.cos(math.pi * (step - 1) / max(1, steps)))
            )
            b1_corr = 1.0 - (b1 ** step)
            b2_corr = 1.0 - (b2 ** step)
            for j in range(d):
                gj = g_theta[j]
                m_t[j] = b1 * m_t[j] + (1.0 - b1) * gj
                v_t[j] = b2 * v_t[j] + (1.0 - b2) * gj * gj
                m_hat = m_t[j] / b1_corr
                v_hat = v_t[j] / b2_corr
                theta[j] = (
                    theta[j] - cur_lr * m_hat / (math.sqrt(v_hat) + eps)
                ) * active[j]

            if aggregation == "sum":
                m_b = b1 * m_b + (1.0 - b1) * g_beta
                v_b = b2 * v_b + (1.0 - b2) * g_beta * g_beta
                mb_hat = m_b / b1_corr
                vb_hat = v_b / b2_corr
                beta = float(
                    beta - cur_lr * mb_hat / (math.sqrt(vb_hat) + eps)
                )

        if local_best_loss < best_loss:
            best_loss = local_best_loss
            best_theta = local_best_theta
            best_beta = local_best_beta

    return best_theta, best_beta, mu, std, best_loss


def make_grouped_folds(
    groups: t.List[t.Dict[str, t.Any]], k_folds: int, group_by: str, seed: int
) -> t.List[t.Tuple[t.List[t.Dict[str, t.Any]], t.List[t.Dict[str, t.Any]]]]:
    buckets: t.Dict[str, t.List[t.Dict[str, t.Any]]] = {}
    for g in groups:
        key = str(g.get(group_by) or g["example_name"])
        buckets.setdefault(key, []).append(g)
    keys = sorted(buckets.keys())
    rng = random.Random(seed)
    rng.shuffle(keys)

    eff_k = min(max(2, k_folds), len(keys))
    folds: t.List[t.List[str]] = [[] for _ in range(eff_k)]
    for i, k in enumerate(keys):
        folds[i % eff_k].append(k)

    splits = []
    for f_idx in range(eff_k):
        val_keys = set(folds[f_idx])
        tr = [g for k, gs in buckets.items() if k not in val_keys for g in gs]
        va = [g for k in val_keys for g in buckets[k]]
        if tr and va:
            splits.append((tr, va))
    return splits


def train_difficulty_model(
    *,
    trace_dirs: t.Sequence[t.Union[str, Path]],
    out_json: t.Optional[t.Union[str, Path]] = None,
    feature_subset: str = "all",
    aggregation: str = "max",
    margin: float = 1.0,
    l2_values: t.Sequence[float] = (0.001, 0.01, 0.05, 0.2, 1.0, 5.0),
    lr: float = 0.05,
    steps: int = 1500,
    restarts: int = 3,
    node_weighting: str = "none",
    cv_folds: int = 5,
    cv_group_by: str = "example_name",
    min_nonzero: int = 3,
    seed: int = 0,
) -> t.Dict[str, t.Any]:
    feature_names = _resolve_feature_subset(feature_subset)
    d = len(feature_names)

    groups, stats = load_trace_groups(
        [Path(p) for p in trace_dirs], feature_names
    )
    print(
        f"[train] loaded {len(groups)} pairwise-usable node groups from {stats['trace_files']} trace files"
    )
    print(f"[train] data stats: {json.dumps(stats, sort_keys=True)}")
    if len(groups) < 2:
        raise SystemExit(
            f"Need at least 2 pairwise-usable node groups, got {len(groups)}"
        )

    l2_list = [float(x) for x in l2_values]
    folds = make_grouped_folds(groups, cv_folds, cv_group_by, seed)
    print(
        f"[train] running {len(folds)}-fold grouped CV (by {cv_group_by}) over l2={l2_list}"
    )

    cv_records = []
    best_l2 = l2_list[0]
    best_cv_key = (-1.0, -1.0, -1.0)

    for l2 in l2_list:
        fold_metrics = []
        for f_idx, (tr_g, va_g) in enumerate(folds):
            th, bt, mu, std, _ = fit_paper_algorithm2(
                tr_g,
                d,
                aggregation=aggregation,
                margin=margin,
                l2=l2,
                lr=lr,
                steps=steps,
                node_weighting=node_weighting,
                min_nonzero=min_nonzero,
                restarts=restarts,
                seed=seed + f_idx * 17,
            )
            m = evaluate_groups(va_g, th, bt, mu, std, aggregation)
            fold_metrics.append(m)

        mean_top1 = sum(m["top1_success"] for m in fold_metrics) / len(fold_metrics)
        mean_pair = sum(m["pair_acc"] for m in fold_metrics) / len(fold_metrics)
        mean_mrr = sum(m["mrr"] for m in fold_metrics) / len(fold_metrics)
        rec = {
            "l2": l2,
            "cv_top1_success": round(mean_top1, 4),
            "cv_pair_acc": round(mean_pair, 4),
            "cv_mrr": round(mean_mrr, 4),
        }
        cv_records.append(rec)
        print(
            f"  l2={l2:g} -> top1={mean_top1:.4f}, pair_acc={mean_pair:.4f}, mrr={mean_mrr:.4f}"
        )
        key = (round(mean_top1, 6), round(mean_pair, 6), round(mean_mrr, 6))
        if key > best_cv_key:
            best_cv_key = key
            best_l2 = l2

    print(
        f"[train] selected best l2={best_l2:g}; refitting on all {len(groups)} groups..."
    )
    theta_s, beta_s, mu, std, final_loss = fit_paper_algorithm2(
        groups,
        d,
        aggregation=aggregation,
        margin=margin,
        l2=best_l2,
        lr=lr,
        steps=steps,
        node_weighting=node_weighting,
        min_nonzero=min_nonzero,
        restarts=max(restarts, 5),
        seed=seed + 999,
    )
    train_metrics = evaluate_groups(groups, theta_s, beta_s, mu, std, aggregation)

    w_orig = [theta_s[j] / std[j] for j in range(d)]
    intercept_orig = float(
        beta_s - sum((mu[j] / std[j]) * theta_s[j] for j in range(d))
    )

    max_diff = 0.0
    for g in groups:
        for c in g["candidates"]:
            for row in c["X"]:
                s_std = (
                    sum(((row[j] - mu[j]) / std[j]) * theta_s[j] for j in range(d))
                    + beta_s
                )
                s_raw = sum(row[j] * w_orig[j] for j in range(d)) + intercept_orig
                max_diff = max(max_diff, abs(s_std - s_raw))
    assert max_diff < 1e-7, f"Unscaling mismatch: max_diff={max_diff}"

    weights_dict = {name: float(val) for name, val in zip(feature_names, w_orig)}
    weights_std_dict = {name: float(val) for name, val in zip(feature_names, theta_s)}

    out = {
        "feature_version": FEATURE_VERSION,
        "feature_names": feature_names,
        "weights": weights_dict,
        "intercept": intercept_orig,
        "score_transform": "sigmoid",
        "score_range": [0.0, 1.0],
        "weights_train_standardized": weights_std_dict,
        "scaler": {
            "mean": {name: float(v) for name, v in zip(feature_names, mu)},
            "std": {name: float(v) for name, v in zip(feature_names, std)},
        },
        "model": {
            "type": "linear",
            "algorithm": "paper_algorithm2_squared_hinge_margin",
            "feature_subset": feature_subset,
            "aggregation": aggregation,
            "margin": float(margin),
            "l2": float(best_l2),
            "node_weighting": node_weighting,
            "min_nonzero": int(min_nonzero),
            "steps": int(steps),
            "final_loss": float(final_loss),
            "unscale_max_diff": float(max_diff),
        },
        "data_stats": stats,
        "cv_summary": cv_records,
        "metrics": train_metrics,
    }

    if out_json:
        out_path = Path(out_json).expanduser().resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(out, indent=2, sort_keys=True), encoding="utf-8")
        print(f"\nWrote model JSON: {out_path}")

    print(f"\n=== Train Metrics ===\n  {json.dumps(train_metrics, indent=2)}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Train QUARRY difficulty model following Paper Algorithm 2."
    )
    parser.add_argument("--trace-dir", action="append", default=None)
    parser.add_argument(
        "--out-json", default="repro_tools/models/difficulty_model_200.json"
    )
    parser.add_argument("--feature-subset", default="all")
    parser.add_argument(
        "--aggregation", choices=["max", "mean", "sum"], default="max"
    )
    parser.add_argument("--margin", type=float, default=1.0)
    parser.add_argument("--l2-grid", default="0.05,1.0,5.0,15.0,40.0,100.0,250.0,500.0")
    parser.add_argument("--lr", type=float, default=0.05)
    parser.add_argument("--steps", type=int, default=1500)
    parser.add_argument("--restarts", type=int, default=3)
    parser.add_argument(
        "--node-weighting", choices=["none", "equal_node"], default="none"
    )
    parser.add_argument("--cv-folds", type=int, default=5)
    parser.add_argument(
        "--cv-group-by",
        choices=["example_name", "project_name"],
        default="project_name",
    )
    parser.add_argument("--min-nonzero", type=int, default=3)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()

    trace_dirs = args.trace_dir or ["repro_tools/traces/coqgym_train_200_dense"]
    l2_values = [float(x.strip()) for x in args.l2_grid.split(",") if x.strip()]
    train_difficulty_model(
        trace_dirs=trace_dirs,
        out_json=args.out_json,
        feature_subset=args.feature_subset,
        aggregation=args.aggregation,
        margin=args.margin,
        l2_values=l2_values,
        lr=args.lr,
        steps=args.steps,
        restarts=args.restarts,
        node_weighting=args.node_weighting,
        cv_folds=args.cv_folds,
        cv_group_by=args.cv_group_by,
        min_nonzero=args.min_nonzero,
        seed=args.seed,
    )


if __name__ == "__main__":
    main()
