from dataclasses import dataclass
import os
import re
import typing as t


PORTABLE_COQ_MIN_VERSION = "8.10"
PORTABLE_COQ_MAX_VERSION = "8.20"


def base_verification_commands() -> t.Tuple[str, ...]:
    return (
        'Add Search Blacklist "Coq.".',
        "Require Import Lia.",
    )


def hammer_import_commands(*, include_hints: bool = True) -> t.Tuple[str, ...]:
    commands = [
        "From Hammer Require Import Hammer.",
        "From Hammer Require Import Tactics.",
    ]
    if include_hints:
        commands.append("From Hammer Require Import Hints.")
    if os.environ.get("QUARRY_DISABLE_HAMMER_CVC4", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        commands.append("Unset Hammer CVC4.")
    return tuple(commands)


def runner_verification_commands(enable_hammer: bool) -> t.Tuple[str, ...]:
    commands = list(base_verification_commands())
    if enable_hammer:
        commands.extend(hammer_import_commands())
    return tuple(commands)


def environment_preamble() -> str:
    commands = list(base_verification_commands())
    commands.extend(hammer_import_commands(include_hints=True))
    commands.append("Create HintDb map.")
    return "\n\n".join(commands)


def _version_from_switch_name(switch_name: str) -> t.Optional[str]:
    match = re.search(r"(?:^|[-_])(?:coq[-_]?)?(\d+\.\d+(?:\.\d+)?)$", switch_name)
    if match is None:
        return None
    return match.group(1)


@dataclass(frozen=True)
class CoqRuntimeProfile:
    declared_version: str
    switch_name: str
    effective_version: t.Optional[str]
    switch_is_override: bool
    enable_hammer: bool

    @property
    def verification_commands(self) -> t.Tuple[str, ...]:
        return runner_verification_commands(self.enable_hammer)

    @property
    def verification_preamble(self) -> str:
        return "\n".join(self.verification_commands)

    def to_json(self) -> t.Dict[str, t.Any]:
        return {
            "declared_coq_version": self.declared_version,
            "active_switch": self.switch_name,
            "effective_coq_version": self.effective_version,
            "switch_is_override": self.switch_is_override,
            "portable_prompt_range": [
                PORTABLE_COQ_MIN_VERSION,
                PORTABLE_COQ_MAX_VERSION,
            ],
            "verification_preamble": list(self.verification_commands),
            "hammer_enabled": self.enable_hammer,
        }

    def render_for_prompt(self) -> str:
        effective = self.effective_version or self.declared_version
        hammer = "on; prefer concrete proofs" if self.enable_hammer else "off"
        return (
            f"Coq {effective}. "
            f"Verifier tactics: lia=on; hammer={hammer}. "
            "Follow the portable Ltac1 rules and checked APIs below."
        )


def get_coq_runtime_profile(
    declared_version: str,
    *,
    enable_hammer: bool,
    switch_override: t.Optional[str] = None,
) -> CoqRuntimeProfile:
    env_override = os.environ.get("QUARRY_COQ_SWITCH")
    override = switch_override if switch_override is not None else env_override
    switch_name = override or f"coq-{declared_version}"
    return CoqRuntimeProfile(
        declared_version=str(declared_version),
        switch_name=switch_name,
        effective_version=_version_from_switch_name(switch_name),
        switch_is_override=bool(override),
        enable_hammer=bool(enable_hammer),
    )


_FAILURE_GUIDANCE: t.Tuple[t.Tuple[str, t.Tuple[str, ...], str], ...] = (
    (
        "identifier",
        (
            "not found in the current environment",
            "reference ",
            "no such hypothesis",
            "unbound value",
        ),
        (
            "Replace the unavailable name. Use only a hypothesis shown in the proof state or "
            "an exact global name in the verified API/context. Do not invent a nearby theorem "
            "name; prove the fact directly if no checked API entry is supplied."
        ),
    ),
    (
        "syntax",
        ("syntax error", "lexer", "illegal begin of vernac", "parse error"),
        (
            "Rewrite the failing command in conservative Ltac1. In particular, replace "
            "`induction x generalizing y` with `revert y; induction x as [...]; intros y`, "
            "and replace `have` with `assert` or `pose proof`."
        ),
    ),
    (
        "goal-closure",
        (
            "wrong bullet",
            "no such goal",
            "incomplete proof",
            "attempt to save an incomplete proof",
            "current bullet",
        ),
        (
            "Preserve the successful prefix and close exactly the displayed foreground goal. "
            "Use explicit bullets/braces, and do not start the next branch until the current "
            "branch has no goals. If the failing token is `Qed.`, add only the missing closing "
            "step (often `reflexivity`, `assumption`, or a named rewrite)."
        ),
    ),
    (
        "rewrite-or-unification",
        (
            "unable to unify",
            "not convertible",
            "found no subterm matching",
            "cannot apply",
            "unable to apply",
        ),
        (
            "Compare the displayed goal with the lemma conclusion before rewriting. Check the "
            "rewrite direction (`rewrite <- H` when needed), instantiate arguments explicitly, "
            "and unfold only the definition blocking conversion."
        ),
    ),
    (
        "arithmetic",
        (
            "cannot find witness",
            "omega could not prove",
            "non-linear",
            "lia",
            "nlia",
        ),
        (
            "Use `lia` only after recursive/list structure and boolean comparisons are exposed, "
            "and only for linear nat/Z arithmetic. Add `%nat` to overloaded arithmetic "
            "under `Z_scope` or `positive_scope`; do not ask `lia` to prove list equalities or nonlinear products."
        ),
    ),
    (
        "scope-or-type",
        ("has type", "while it is expected", "expected to have type", "scope"),
        (
            "Repair the local type/scope mismatch before changing the proof plan. List indices, "
            "`length`, `nth`, `seq`, `S.cardinal`, and `max_deg` use `nat`; annotate overloaded "
            "comparisons/arithmetic with `%nat` when `Z_scope` or `positive_scope` is open."
        ),
    ),
)


def coq_failure_guidance(error_message: str) -> str:
    normalized = (error_message or "").lower()
    for category, markers, guidance in _FAILURE_GUIDANCE:
        if any(marker in normalized for marker in markers):
            return f"Failure category: {category}. {guidance}"
    return (
        "Failure category: other. Preserve every command that already worked, inspect the "
        "displayed hypotheses and goal literally, and make the smallest proof-only change. "
        "Do not change the theorem statement or introduce unchecked global names."
    )


_API_HINT_GROUPS: t.Tuple[t.Tuple[t.Tuple[str, ...], t.Tuple[str, ...]], ...] = (
    (
        ("m.find", "m.add", "m.remove", "m.in", "m.mapsto", "m.empty", "m.equal", "m.equiv", "!!"),
        (
            "WF.add_o",
            "WF.add_eq_o",
            "WF.add_neq_o",
            "WF.remove_o",
            "WF.remove_eq_o",
            "WF.remove_neq_o",
            "WF.find_mapsto_iff",
            "WF.in_find_iff",
            "WF.empty_o",
            "WF.map_o",
            "WF.map_mapsto_iff",
            "WP.F.add_o",
            "WP.F.remove_o",
            "WP.F.in_find_iff",
        ),
    ),
    (
        ("s.in", "s.add", "s.remove", "s.subset", "s.equal", "s.empty", "s.union", "s.inter", "s.diff", "s.singleton", "∈"),
        (
            "SP.FM.add_iff",
            "SP.FM.remove_iff",
            "SP.FM.union_iff",
            "SP.FM.inter_iff",
            "SP.FM.diff_iff",
            "SP.FM.singleton_iff",
            "SP.FM.empty_iff",
            "SP.Dec.F.add_iff",
            "SP.Dec.F.remove_iff",
            "SP.remove_diff_singleton",
        ),
    ),
    (
        ("s.cardinal", "cardinal", "max_deg", "degree"),
        (
            "SP.remove_cardinal_1",
            "SP.add_cardinal_2",
            "SP.subset_cardinal",
            "SP.cardinal_1",
            "SP.cardinal_2",
            "SP.equal_cardinal",
            "Nat.le_antisymm",
            "Nat.le_trans",
            "Nat.max_lub_iff",
            "Nat.le_max_l",
            "Nat.le_max_r",
        ),
    ),
    (("positive", "pos.", "e.eq"), ("Pos.eqb_eq", "Pos.eq_dec", "E.eq_dec")),
    (
        ("ensemble", "included", "same_set", "couple", "empty_set"),
        (
            "Extensionality_Ensembles",
            "Same_set",
            "Included",
            "Union_introl",
            "Union_intror",
            "Couple_l",
            "Couple_r",
        ),
    ),
    (
        ("rle", "rlt", "rplus", "rmult", "%r", "rabs", "rsqr"),
        ("Rle_trans", "Rlt_le_trans", "Rle_lt_trans", "Rplus_le_compat", "Rmult_le_compat"),
    ),
    (("++", " app ", "app_"), ("app_nil_r", "app_assoc", "app_comm_cons")),
    (("rev", "reverse"), ("length_rev", "rev_involutive", "rev_app_distr", "rev_nth")),
    ((" find ", "list.find"), ("find_some", "find_none")),
    (("flat_map",), ("in_flat_map",)),
    ((" map ", "map (", "map_"), ("in_map_iff", "map_app", "map_length")),
    (("filter",), ("filter_In", "filter_app")),
    (("seq",), ("in_seq",)),
    (("nth",), ("nth_error_In", "nth_error_Some", "nth_map")),
    (("existsb",), ("existsb_exists",)),
    (("forallb",), ("forallb_forall",)),
    (
        (" nat", "le ", "lt ", "<="),
        ("Nat.le_antisymm", "Nat.le_trans", "le_n_S", "le_S_n", "Nat.add_comm", "Nat.add_assoc"),
    ),
)


def relevant_api_candidates(
    context_and_goal: str, *, max_candidates: int = 24
) -> t.List[str]:
    padded = f" {(context_and_goal or '').lower()} "
    candidates: t.List[str] = []
    for triggers, names in _API_HINT_GROUPS:
        if not any(trigger in padded for trigger in triggers):
            continue
        for name in names:
            if name not in candidates:
                candidates.append(name)
            if len(candidates) >= max_candidates:
                return candidates
    return candidates


def format_verified_api_context(
    check_identifier: t.Callable[[str], t.Optional[str]],
    context_and_goal: str,
    *,
    max_entries: int = 16,
) -> str:
    entries: t.List[str] = []
    for identifier in relevant_api_candidates(context_and_goal):
        try:
            checked = check_identifier(identifier)
        except Exception:
            checked = None
        if not checked:
            continue
        compact = re.sub(r"\s+", " ", checked).strip()
        entries.append(compact)
        if len(entries) >= max_entries:
            break
    if not entries:
        return "(none)"
    return "\n".join(f"- {entry}" for entry in entries)
