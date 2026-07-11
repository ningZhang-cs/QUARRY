import copy
from dataclasses import replace as dataclass_replace
import hashlib
import json
import os
from pathlib import Path
import re
import time
import traceback
import typing as t

import tiktoken

from src.coq_runtime import (
    base_verification_commands,
    coq_failure_guidance,
    format_verified_api_context,
    get_coq_runtime_profile,
    hammer_import_commands,
)
from src.coq_serapy_util import (
    Coq,
    CoqError,
    LemmaLocation,
    NON_IDENTIFIERS,
    kill_comments,
    parse_identifiers_in_definition,
    proof_context_to_str,
)
from src.dataset import Example
from src.environment import Environment
from src.llm import (
    SystemMessage,
    Usage,
    UserMessage,
    chat,
)
from src.llm.types import ChatMessage, OpenaiChatPromptConfig
from src.strategy.types_renamed import MakeAgentAndEnvironment
from src.utils import get_logger

from .leaf_solver import CobblestoneLeafSolver, LeafSolver
from .models import (
    Goal,
    ProofStack,
    ProvenContext,
    RecursiveDecomposeConfig,
    normalize_declaration_signature,
)
from .utils import (
    estimate_lemma_difficulty,
    rank_decomposition_candidates,
    rank_decomposition_candidates_with_llm,
)
from .weight_learning.mvp_learn_weights import (
    FEATURE_VERSION as WLEARN_FEATURE_VERSION,
    extract_sublemma_features,
    score_sublemma_features,
)


LOGGER = get_logger("strategy.recursive_decompose.runner")


_CHAT_SYSTEM_PROMPT = (
    "You are an expert Coq proof assistant. "
    "Output MUST be plain text containing only zero or more [LEMMA] ... [END] blocks "
    "(statement only, no proof), followed by exactly one [TARGET] ... [END] block "
    "(statement and complete proof). No explanations or markdown."
)

_PURE_PROOF_SYSTEM_PROMPT = (
    "You are an expert Coq proof assistant repairing one proof. "
    "Output plain Coq code only. Start with Proof. and end with Qed. or Defined. "
    "Do not output a theorem statement, block tags, markdown, or explanations."
)

_DECL_START_RE = re.compile(
    r"^(?:(?:Local|Global|Program|Polymorphic)\s+)*"
    r"(Lemma|Theorem|Corollary|Proposition|Fact|Remark|Example)\s+"
    r"([A-Za-z_][A-Za-z0-9_']*)\b",
    flags=re.DOTALL,
)

_DEF_START_RE = re.compile(
    r"^(?:(?:Local|Global|Program|Polymorphic)\s+)*"
    r"(Definition|Fixpoint|CoFixpoint|Inductive|CoInductive|Record|Class|Structure|Variant|Function)\s+"
    r"([A-Za-z_][A-Za-z0-9_']*)\b",
    flags=re.DOTALL,
)

_PROOF_SPLIT_RE = re.compile(
    r"\bProof(?:\s+(?:with|using)\b(?:(?!\.(?:\s|$)).)*)?\.",
    flags=re.DOTALL,
)

_PROOF_HEADER_CMD_RE = re.compile(
    r"^(?:Proof(?:\s+(?:with|using)\b(?:(?!\.(?:\s|$)).)*)?|Next\s+Obligation|Obligation\s+\d+(?:\s+of\s+\S+)?)\.\s*$",
    flags=re.DOTALL,
)

_ADMIT_PROOF_RE = re.compile(
    r"Proof(?:\s+(?:with|using)\b(?:(?!\.(?:\s|$)).)*)?\..*?(?:Qed|Defined)\.",
    flags=re.DOTALL,
)

_UNICODE_NORM = {
    "→": "->",
    "∀": "forall",
    "∃": "exists",
    "∧": "/\\",
    "∨": "\\/",
    "≤": "<=",
    "≥": ">=",
    "≠": "<>",
    "¬": "~",
}

_COQ_SKIP_IDENTIFIERS = {
    "then",
    "return",
    "of",
    "at",
    "struct",
    "using",
    "where",
    "try",
    "do",
    "repeat",
    "intros",
    "intro",
    "apply",
    "rewrite",
    "unfold",
    "simpl",
    "destruct",
    "induction",
    "split",
    "left",
    "right",
    "exists",
    "exact",
    "auto",
    "eauto",
    "reflexivity",
    "assumption",
    "contradiction",
    "discriminate",
    "inversion",
    "subst",
    "clear",
    "revert",
    "generalize",
    "assert",
    "pose",
    "Prop",
    "Type",
    "Set",
    "SProp",
    "bool",
    "true",
    "false",
    "Some",
    "None",
    "eq",
    "and",
    "or",
    "not",
    "ex",
    "le",
    "lt",
    "ge",
    "gt",
    "iff",
    "True",
    "False",
}


def _is_per_example_timeout(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) and exc.__class__.__name__ == "PerExampleTimeoutError"


def _normalize_unicode_coq(text: str) -> str:
    s = text or ""
    for k, v in _UNICODE_NORM.items():
        s = s.replace(k, v)
    return s


def _admit_proofs(context_script: str) -> str:
    if not context_script:
        return ""
    return _ADMIT_PROOF_RE.sub("Proof. Admitted.", context_script)


def _extract_identifiers_from_text(text: str) -> t.Set[str]:
    ids: t.Set[str] = set()
    try:
        raw = parse_identifiers_in_definition(text or "")
    except Exception:
        raw = set(
            re.findall(
                r"[A-Za-z_][A-Za-z0-9_']*(?:\.[A-Za-z_][A-Za-z0-9_']*)*",
                text or "",
            )
        )
    for tok in raw:
        if (
            not tok
            or tok in NON_IDENTIFIERS
            or tok in _COQ_SKIP_IDENTIFIERS
            or len(tok) <= 1
        ):
            continue
        ids.add(tok)
        if "." in tok:
            tail = tok.split(".")[-1]
            if (
                len(tail) > 1
                and tail not in NON_IDENTIFIERS
                and tail not in _COQ_SKIP_IDENTIFIERS
            ):
                ids.add(tail)
    return ids


def _parse_file_prefix_structure(
    location: t.Optional[LemmaLocation], proposition_command: t.Optional[str]
) -> t.Dict[str, t.Any]:
    commands: t.List[str] = []
    if location is not None:
        try:
            commands = location.file_commands(proposition_command)
        except Exception:
            try:
                commands = location.file_commands(None)
            except Exception:
                commands = []

    imports: t.List[str] = []
    open_scopes: t.List[str] = []
    modules: t.List[str] = []
    notations: t.List[str] = []
    ltacs: t.List[str] = []
    local_defs: t.List[t.Tuple[str, str]] = []
    preceding_lemmas: t.List[t.Tuple[str, str]] = []
    lemma_names_before: t.List[str] = []
    section_stack: t.List[t.Tuple[str, t.List[str]]] = []

    in_proof = False
    for raw_cmd in commands:
        cmd = kill_comments(raw_cmd).strip()
        if not cmd:
            continue

        if in_proof:
            if re.match(r"^(?:Qed|Defined|Admitted|Abort|Save)\b", cmd):
                in_proof = False
            continue

        if _PROOF_HEADER_CMD_RE.match(cmd):
            in_proof = True
            continue

        m_sec = re.match(r"^Section\s+([A-Za-z_][A-Za-z0-9_']*)\s*\.", cmd)
        if m_sec:
            section_stack.append((m_sec.group(1), [cmd]))
            continue

        m_end = re.match(r"^End\s+([A-Za-z_][A-Za-z0-9_']*)\s*\.", cmd)
        if m_end:
            end_name = m_end.group(1)
            if section_stack and section_stack[-1][0] == end_name:
                section_stack.pop()
            continue

        if re.match(r"^(?:From\s+\S+\s+)?Require\b", cmd) or re.match(
            r"^(?:Import|Export)\s+", cmd
        ):
            if cmd not in imports:
                imports.append(cmd)
            continue

        if re.match(r"^(?:(?:Local|Global)\s+)?Open\s+Scope\b", cmd):
            open_scopes.append(cmd)
            continue

        if re.match(r"^(?:Declare\s+)?Module\b", cmd):
            if len(cmd) <= 240:
                modules.append(cmd)
            continue

        if re.match(r"^(?:(?:Local|Global|Reserved)\s+)?(?:Notation|Infix)\b", cmd):
            if len(cmd) <= 240:
                notations.append(cmd)
            continue

        if re.match(r"^(?:(?:Local|Global)\s+)?(?:Ltac|Tactic\s+Notation)\b", cmd):
            first_line = " ".join(cmd.split())
            if len(first_line) > 140:
                first_line = first_line[:137] + "..."
            ltacs.append(first_line)
            continue

        if section_stack and re.match(
            r"^(?:(?:Local)\s+)?(?:Variable|Variables|Hypothesis|Hypotheses|Context|Let)\b",
            cmd,
        ):
            section_stack[-1][1].append(cmd)
            continue

        m_def = _DEF_START_RE.match(cmd)
        if m_def:
            local_defs.append((m_def.group(2), cmd))
            continue

        m_lem = _DECL_START_RE.match(cmd)
        if m_lem:
            lname = m_lem.group(2)
            preceding_lemmas.append((lname, cmd))
            if lname not in lemma_names_before:
                lemma_names_before.append(lname)
            continue

        if not section_stack and re.match(
            r"^(?:(?:Local)\s+)?(?:Axiom|Axioms|Parameter|Parameters|Variable|Variables|Hypothesis|Hypotheses|Context|Let)\b",
            cmd,
        ):
            parts = cmd.split()
            if len(parts) >= 2:
                local_defs.append((parts[1].rstrip(":."), cmd))
            continue

    active_section_lines: t.List[str] = []
    active_section_names: t.List[str] = []
    for sname, slines in section_stack:
        active_section_names.append(sname)
        active_section_lines.extend(slines)

    return {
        "imports": imports,
        "open_scopes": open_scopes,
        "modules": modules,
        "notations": notations,
        "ltacs": ltacs,
        "active_section_names": active_section_names,
        "active_section_lines": active_section_lines,
        "local_defs": local_defs,
        "preceding_lemmas": preceding_lemmas,
        "lemma_names_before": lemma_names_before,
    }


class RecursiveDecomposeRunner:
    _DEFAULT_DECOMPOSE_PROMPT_MAX_TOKENS = 2400
    _DEFAULT_PROVEN_CONTEXT_MAX_TOKENS = 600
    _GPT4_ENCODING = tiktoken.encoding_for_model("gpt-4")

    def __init__(
        self,
        example: Example,
        make_agent_and_environment: MakeAgentAndEnvironment,
        config: RecursiveDecomposeConfig,
        usage: Usage,
    ):
        self.example = example
        self.make_agent_and_environment = make_agent_and_environment
        self.config = config
        self.usage = usage

        self.coq_runtime_profile = get_coq_runtime_profile(
            str(self.example.location.coq_version),
            enable_hammer=bool(self.config.enable_hammer),
        )

        max_req_raw = getattr(self.config, "max_requests_per_example", None)
        self.max_requests_per_example: t.Optional[int] = (
            int(max_req_raw) if max_req_raw is not None else None
        )
        if self.max_requests_per_example is not None and self.max_requests_per_example < 0:
            self.max_requests_per_example = 0
        self._request_budget_used: int = 0
        self._request_budget_exhausted: bool = False

        self.refine_candidate_triggered: int = 0
        self.refine_candidate_llm_calls: int = 0
        self.refine_candidate_succeeded: int = 0

        self.stack = ProofStack()
        self.proven_context = ProvenContext()

        self.candidate_decompositions: t.Dict[
            int,
            t.Dict[
                str,
                t.List[
                    t.Tuple[
                        t.List[t.Tuple[str, str]],
                        t.Tuple[str, str],
                        int,
                        int,
                    ]
                ],
            ],
        ] = {}
        self.goal_failure_count: t.Dict[str, int] = {}

        self._verifier_coq: t.Optional[Coq] = None
        self._verifier_runs: int = 0
        self._last_hammer_reconstruction: t.Optional[str] = None
        self._hammer_preamble_loaded: bool = False
        self._verified_lemma_cache: t.Dict[str, str] = {}

        self._intros_difficulty_cache: t.Dict[str, float] = {}
        self._intros_state_cache: t.Dict[str, t.Optional[t.Dict[str, t.Any]]] = {}
        self._intros_state_meta_cache: t.Dict[str, t.Dict[str, t.Any]] = {}
        self._intros_difficulty_runs: int = 0

        self._verified_api_context: t.Dict[str, str] = {}
        self._search_cache: t.Dict[str, t.List[str]] = {}
        self._dynamic_def_cache: t.Dict[str, t.Optional[str]] = {}
        self._locate_cache: t.Dict[str, t.Optional[str]] = {}
        self._env_definitions_map: t.Dict[str, str] = {}
        self._initial_defs_loaded: bool = False
        self._rename_counter: int = 0
        self._coq_call_max_retries: int = 3

        self._prefix_struct: t.Dict[str, t.Any] = _parse_file_prefix_structure(
            self.example.location,
            self.example.proposition_command,
        )
        self.file_lemma_names: t.List[str] = list(
            self._prefix_struct.get("lemma_names_before") or []
        )
        for dname, dtext in self._prefix_struct.get("local_defs") or []:
            if dname not in self._env_definitions_map:
                self._env_definitions_map[dname] = dtext

        self.project_context = self._build_dynamic_project_context(
            self.example.proposition_command,
            token_budget=1400,
            allow_coq_lookup=False,
        )

        self.leaf_solver = self._create_leaf_solver()

        self._trace_enabled = bool(getattr(self.config, "trace_enabled", False))
        self._trace_dir: t.Optional[Path] = None
        self._trace_run_id = getattr(self.config, "trace_run_id", None)
        self._trace_write_intros_state = bool(
            getattr(self.config, "trace_write_intros_state", False)
        )
        self._trace_nodes_path: t.Optional[Path] = None
        self._trace_candidates_path: t.Optional[Path] = None
        self._trace_nodes_seen: t.Set[str] = set()

        if self._trace_enabled:
            trace_dir_raw = getattr(self.config, "trace_dir", None)
            if trace_dir_raw:
                self._trace_dir = Path(trace_dir_raw).expanduser().resolve()
            else:
                self._trace_dir = Path(".").resolve() / "trace"
            self._trace_dir.mkdir(parents=True, exist_ok=True)
            self._trace_nodes_path = self._trace_dir / "nodes.jsonl"
            self._trace_candidates_path = self._trace_dir / "candidates.jsonl"
            self._trace_nodes_path.write_text("", encoding="utf-8")
            self._trace_candidates_path.write_text("", encoding="utf-8")
        self._trace_root_candidate_id: t.Optional[str] = None

        self._difficulty_model: t.Optional[t.Dict[str, t.Any]] = None
        self._difficulty_model_path: t.Optional[Path] = None
        self._load_difficulty_model()

        llm_output_max_tokens = int(
            os.environ.get("LLM_MAX_TOKENS")
            or os.environ.get("OPENROUTER_MAX_TOKENS")
            or "4096"
        )
        self.llm_config = OpenaiChatPromptConfig(
            model=config.model,
            n=1,
            max_tokens=llm_output_max_tokens,
            temperature=config.temperature,
        )
        self.refinement_config = OpenaiChatPromptConfig(
            model=config.model,
            n=1,
            max_tokens=llm_output_max_tokens,
            temperature=config.temperature,
        )

        prompt_dir = (
            Path(__file__).parent.parent.parent
            / "evaluation"
            / "recursive_decompose"
            / "prompts"
        )
        decompose_path = prompt_dir / "decompose_proof.txt"
        with open(decompose_path, "r", encoding="utf-8") as f:
            self.decompose_template = f.read()

        self.direct_proof_template = None
        need_direct = bool(
            getattr(self.config, "use_direct_proof_prompt", False)
        ) or bool(getattr(self.config, "only_direct_proof", False))
        if need_direct:
            direct_name = getattr(
                self.config, "direct_proof_prompt_file", "direct_proof.txt"
            )
            direct_path = prompt_dir / direct_name
            if direct_path.exists():
                with open(direct_path, "r", encoding="utf-8") as f:
                    self.direct_proof_template = f.read()
            else:
                LOGGER.warning(
                    f"Direct-proof prompt not found: {direct_path}. Disable direct prompt."
                )
                self.config.use_direct_proof_prompt = False

        try:
            with open(prompt_dir / "refinement_prompt.txt", "r", encoding="utf-8") as f:
                self.refinement_template = f.read()
        except Exception:
            self.refinement_template = None
            self.config.enable_refinement = False

        max_minutes_raw = getattr(self.config, "max_minutes_per_example", None)
        self.max_minutes_per_example: t.Optional[float] = (
            float(max_minutes_raw) if max_minutes_raw is not None else None
        )
        if self.max_minutes_per_example is not None and self.max_minutes_per_example < 0:
            self.max_minutes_per_example = 0.0
        self._example_started_at_monotonic = time.monotonic()
        self._time_budget_exhausted_logged = False

        LOGGER.info("RecursiveDecomposeRunner initialized")

    def _remaining_time_budget_seconds(self) -> t.Optional[float]:
        if self.max_minutes_per_example is None:
            return None
        return self.max_minutes_per_example * 60.0 - (
            time.monotonic() - self._example_started_at_monotonic
        )

    def _check_time_budget(self, reason: str) -> bool:
        remaining_seconds = self._remaining_time_budget_seconds()
        if remaining_seconds is None or remaining_seconds > 0:
            return False
        if not self._time_budget_exhausted_logged:
            LOGGER.warning(
                "recursive decompose soft time budget exhausted",
                extra={
                    "example": self.example.name,
                    "max_minutes_per_example": self.max_minutes_per_example,
                    "reason": reason,
                },
            )
            print(
                f"  Time budget exhausted ({self.max_minutes_per_example} min) at {reason}"
            )
            self._time_budget_exhausted_logged = True
        return True

    def get_refinement_stats(self) -> t.Dict[str, t.Any]:
        return {
            "candidate_proof": {
                "triggered": int(self.refine_candidate_triggered),
                "llm_calls": int(self.refine_candidate_llm_calls),
                "succeeded": int(self.refine_candidate_succeeded),
            }
        }

    def _gpt4_token_count(self, text: str) -> int:
        if not text:
            return 0
        return len(self._GPT4_ENCODING.encode(text))

    def _truncate_text_by_gpt4_tokens(
        self, text: str, max_tokens: int, *, keep_tail: bool
    ) -> str:
        s = text or ""
        max_tokens = int(max_tokens)
        if max_tokens <= 0:
            return ""
        toks = self._GPT4_ENCODING.encode(s)
        if len(toks) <= max_tokens:
            return s
        toks2 = toks[-max_tokens:] if keep_tail else toks[:max_tokens]
        return self._GPT4_ENCODING.decode(toks2)

    def _create_leaf_solver(self) -> LeafSolver:
        if self.config.leaf_solver_type == "cobblestone":
            return CobblestoneLeafSolver(runner=self)
        if self.config.leaf_solver_type == "tree_search":
            raise NotImplementedError("Tree search leaf solver not implemented yet")
        if self.config.leaf_solver_type == "hammer_only":
            raise NotImplementedError("Hammer-only leaf solver not implemented yet")
        raise ValueError(f"Unknown leaf solver type: {self.config.leaf_solver_type}")

    def _get_or_create_verifier_coq(self) -> Coq:
        if self._verifier_coq is not None:
            return self._verifier_coq

        coq = Coq(
            lemma_location=self.example.location,
            proposition_command=self.example.proposition_command,
        )

        try:
            setattr(coq.coq.backend, "verbosity", 1)
        except Exception:
            pass

        try:
            coq.run_preamble("\n".join(base_verification_commands()))
        except Exception as e:
            try:
                coq.teardown()
            except Exception:
                pass
            if _is_per_example_timeout(e):
                raise
            raise RuntimeError(
                f"Required verifier preamble (Lia) failed: {type(e).__name__}: {e}"
            ) from e

        self._hammer_preamble_loaded = False
        if self.config.enable_hammer:
            try:
                coq.run_preamble("\n".join(hammer_import_commands()))
                self._hammer_preamble_loaded = True
            except Exception as e:
                if _is_per_example_timeout(e):
                    raise
                LOGGER.warning(
                    f"Verifier preamble (Hammer) failed: {type(e).__name__}: {e}"
                )

        self._verifier_coq = coq
        return coq

    def _teardown_verifier_coq(self) -> None:
        if self._verifier_coq is None:
            return
        try:
            self._verifier_coq.teardown()
        except Exception as e:
            LOGGER.warning(f"Failed to teardown verifier coq: {e}")
        finally:
            self._verifier_coq = None
            self._hammer_preamble_loaded = False

    def _safe_locate(self, coq: Coq, ident: str) -> t.Optional[str]:
        if ident in self._locate_cache:
            return self._locate_cache[ident]
        try:
            loc = coq.locate(ident)
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            loc = None
        self._locate_cache[ident] = loc
        return loc

    def _safe_search_identifier(self, coq: Coq, ident: str) -> t.List[str]:
        if ident in self._search_cache:
            return self._search_cache[ident]
        results: t.List[str] = []
        try:
            if hasattr(coq, "reset"):
                coq.reset()
            raw = coq.search_identifier(ident, limit=15)
            for item in raw:
                if len(item) <= 220:
                    results.append(item)
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            results = []
        self._search_cache[ident] = results
        return results

    @staticmethod
    def _extract_hyp_names(intros_state: t.Optional[t.Dict[str, t.Any]]) -> t.Set[str]:
        hyp_names: t.Set[str] = set()
        if not intros_state:
            return hyp_names
        for h in intros_state.get("hyps") or []:
            if ":" in h:
                lhs = h.split(":", 1)[0]
                for nm in re.split(r"[\s,]+", lhs.strip()):
                    if nm:
                        hyp_names.add(nm)
        return hyp_names

    def _ensure_initial_definitions(self) -> None:
        if self._initial_defs_loaded:
            return
        self._initial_defs_loaded = True

        try:
            ist = self._get_intros_proof_state(self.example.proposition_command)
            coq = self._get_or_create_verifier_coq()
            if hasattr(coq, "reset"):
                coq.reset()
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            if isinstance(e, RuntimeError) and "Required verifier preamble" in str(e):
                raise
            return

        if not (hasattr(coq, "locate") and hasattr(coq, "print")):
            return

        root_parts = [self.example.proposition_command or ""]
        if ist:
            root_parts.extend(ist.get("hyps") or [])
            root_parts.append(str(ist.get("goal") or ""))
        hyp_names = self._extract_hyp_names(ist)

        frontier = _extract_identifiers_from_text("\n".join(root_parts)) - hyp_names
        expanded: t.Set[str] = set()
        fetched = 0

        for _hop in range(2):
            if not frontier or fetched >= 16:
                break
            next_frontier: t.Set[str] = set()
            for ident in sorted(frontier):
                if ident in expanded:
                    continue
                expanded.add(ident)

                if ident in self._env_definitions_map:
                    next_frontier |= _extract_identifiers_from_text(
                        self._env_definitions_map[ident]
                    )
                    continue

                if ident in self._dynamic_def_cache:
                    cached_val = self._dynamic_def_cache[ident]
                    if cached_val:
                        self._env_definitions_map[ident] = cached_val
                        next_frontier |= _extract_identifiers_from_text(cached_val)
                    continue

                if fetched >= 16:
                    break

                loc = self._safe_locate(coq, ident)
                if loc is None or "Coq." in loc or "No object of basename" in loc:
                    self._dynamic_def_cache[ident] = None
                    continue

                val: t.Optional[str] = None
                try:
                    val = coq.print(ident) or coq.check(ident)
                except Exception as e:
                    if _is_per_example_timeout(e):
                        raise
                    val = None

                cleaned = val.strip() if val else None
                self._dynamic_def_cache[ident] = cleaned
                if cleaned:
                    self._env_definitions_map[ident] = cleaned
                    fetched += 1
                    next_frontier |= _extract_identifiers_from_text(cleaned)

            frontier = (next_frontier - expanded) - hyp_names

    def _ensure_goal_definitions(
        self,
        goal_statement: str,
        intros_text: str,
        hyp_names: t.Set[str],
    ) -> None:
        ids = _extract_identifiers_from_text(f"{goal_statement}\n{intros_text}") - hyp_names
        missing = [
            ident
            for ident in sorted(ids)
            if ident not in self._env_definitions_map
            and ident not in self._dynamic_def_cache
        ]
        if not missing:
            return
        try:
            coq = self._get_or_create_verifier_coq()
            if hasattr(coq, "reset"):
                coq.reset()
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            return

        if not (hasattr(coq, "locate") and hasattr(coq, "print")):
            return

        fetched = 0
        for ident in missing:
            if fetched >= 5:
                break
            loc = self._safe_locate(coq, ident)
            if loc is None or "Coq." in loc or "No object of basename" in loc:
                self._dynamic_def_cache[ident] = None
                continue
            try:
                val = coq.print(ident) or coq.check(ident)
            except Exception as e:
                if _is_per_example_timeout(e):
                    raise
                val = None
            cleaned = val.strip() if val else None
            self._dynamic_def_cache[ident] = cleaned
            if cleaned:
                self._env_definitions_map[ident] = cleaned
                fetched += 1

    def _get_verified_api_context(self, goal_statement: str) -> str:
        cache_key = self._normalize_stmt_key(goal_statement)
        if cache_key in self._verified_api_context:
            return self._verified_api_context[cache_key]

        entries: t.List[str] = []
        seen_names: t.Set[str] = set()
        hyps_text = ""
        goal_text = ""

        try:
            coq = self._get_or_create_verifier_coq()
            ist = None
            if hasattr(self, "_intros_state_cache") and hasattr(coq, "run_code_iter"):
                ist = self._get_intros_proof_state(goal_statement)
                if ist:
                    hyps_text = "\n".join(ist.get("hyps") or [])
                    goal_text = str(ist.get("goal") or "")

            prefix_struct = getattr(self, "_prefix_struct", None) or {}
            env_defs = getattr(self, "_env_definitions_map", None) or {}

            if hasattr(coq, "search_identifier") and hasattr(coq, "locate"):
                if hasattr(coq, "reset"):
                    coq.reset()
                goal_ids = _extract_identifiers_from_text(goal_text or goal_statement)
                all_ids = _extract_identifiers_from_text(
                    f"{goal_statement}\n{hyps_text}\n{goal_text}"
                )
                hyp_names = self._extract_hyp_names(ist)
                preceding_names = set(prefix_struct.get("lemma_names_before") or [])

                candidate_idents: t.List[str] = []
                for ident in sorted(goal_ids - hyp_names, key=lambda x: (-len(x), x)):
                    candidate_idents.append(ident)
                for ident in sorted(
                    (all_ids - goal_ids) - hyp_names, key=lambda x: (-len(x), x)
                ):
                    candidate_idents.append(ident)

                searched_idents: t.List[str] = []
                for ident in candidate_idents:
                    if len(searched_idents) >= 3:
                        break
                    loc = self._safe_locate(coq, ident)
                    if loc is None or "Coq." in loc or "No object of basename" in loc:
                        continue
                    searched_idents.append(ident)

                raw_searched: t.List[t.Tuple[float, str, str]] = []
                for ident in searched_idents:
                    for sig in self._safe_search_identifier(coq, ident):
                        m = re.match(r"^([A-Za-z0-9_.']+):", sig)
                        lname = m.group(1) if m else ""
                        short_name = lname.split(".")[-1] if lname else ""
                        if short_name in preceding_names or lname in seen_names:
                            continue
                        if (
                            short_name in env_defs
                            and ": forall" not in sig
                            and "->" not in sig
                        ):
                            continue
                        sig_ids = _extract_identifiers_from_text(sig)
                        overlap = (
                            len(sig_ids & goal_ids) * 2.0
                            + len(sig_ids & all_ids) * 0.5
                        )
                        score = overlap - 0.002 * len(sig)
                        raw_searched.append((score, lname or sig[:40], sig))

                raw_searched.sort(key=lambda x: -x[0])
                for _score, lname, sig in raw_searched:
                    if lname in seen_names:
                        continue
                    seen_names.add(lname)
                    entries.append(f"- {sig}")
                    if len(entries) >= 8:
                        break

            imports = prefix_struct.get("imports") or []
            context_tail = (
                " ".join(imports)
                if imports
                else str(getattr(self, "project_context", "") or "")
            )
            source = f"{goal_statement or ''}\n{hyps_text}\n{goal_text}\n{context_tail}"
            checked_card = format_verified_api_context(coq.check, source)
            if checked_card and checked_card.strip() != "(none)":
                checked_added = 0
                for ln in checked_card.splitlines():
                    s = ln.strip()
                    if not s:
                        continue
                    body = s[2:].strip() if s.startswith("- ") else s
                    name_key = body.split(":", 1)[0].strip()
                    if name_key in seen_names:
                        continue
                    seen_names.add(name_key)
                    entries.append(s)
                    checked_added += 1
                    if checked_added >= 6:
                        break
        except RuntimeError as e:
            if "Required verifier preamble" in str(e):
                raise
            LOGGER.warning(
                "Failed to build verified API context: %s: %s",
                type(e).__name__,
                e,
            )
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            LOGGER.warning(
                "Failed to build verified API context: %s: %s",
                type(e).__name__,
                e,
            )

        result = "\n".join(entries) if entries else "(none)"
        self._verified_api_context[cache_key] = result
        return result

    def _build_scope_and_section_notes(self) -> str:
        notes: t.List[str] = []
        open_scopes = self._prefix_struct.get("open_scopes") or []
        if open_scopes:
            joined = " ".join(open_scopes).lower()
            hints: t.List[str] = []
            if "positive" in joined:
                hints.append("use `%nat` for nat <=/< /+/-")
            if "z_scope" in joined:
                hints.append("use `%nat` for nat arithmetic")
            if "r_scope" in joined:
                hints.append("disambiguate `%R` vs `%nat`")
            tail = f" ({'; '.join(hints)})" if hints else ""
            notes.append("Open scopes: " + " ".join(open_scopes) + tail)

        sec_names = self._prefix_struct.get("active_section_names") or []
        sec_lines = self._prefix_struct.get("active_section_lines") or []
        if sec_names:
            compact_sec = " | ".join(" ".join(x.split()) for x in sec_lines[:6])[:300]
            notes.append(f"Active Section(s) {', '.join(sec_names)}: {compact_sec}")

        return "\n".join(notes) if notes else "(none)"

    def _build_dynamic_project_context(
        self,
        goal_statement: str,
        token_budget: int,
        *,
        allow_coq_lookup: bool = True,
    ) -> str:
        ist = None
        intros_text = ""
        hyp_names: t.Set[str] = set()
        if allow_coq_lookup:
            self._ensure_initial_definitions()
            ist = self._get_intros_proof_state(goal_statement)
            if ist:
                intros_text = (
                    "\n".join(ist.get("hyps") or [])
                    + "\n"
                    + str(ist.get("goal") or "")
                )
                hyp_names = self._extract_hyp_names(ist)
            self._ensure_goal_definitions(goal_statement, intros_text, hyp_names)

        goal_ids = _extract_identifiers_from_text(
            f"{goal_statement}\n{str(ist.get('goal') or '') if ist else ''}"
        )
        all_ids = _extract_identifiers_from_text(f"{goal_statement}\n{intros_text}")

        sections: t.List[str] = []
        used_tokens = 0

        def add_block(header: str, items: t.List[str], cap_tokens: int) -> None:
            nonlocal used_tokens
            if not items or cap_tokens <= 20:
                return
            kept: t.List[str] = [header]
            block_toks = self._gpt4_token_count(header + "\n")
            for item in items:
                s = item.strip()
                if not s:
                    continue
                t_item = self._gpt4_token_count(s + "\n")
                if len(kept) > 1 and block_toks + t_item > cap_tokens:
                    break
                if len(kept) == 1 and block_toks + t_item > cap_tokens:
                    s = self._truncate_text_by_gpt4_tokens(
                        s, max(40, cap_tokens - block_toks), keep_tail=False
                    )
                    t_item = self._gpt4_token_count(s + "\n")
                kept.append(s)
                block_toks += t_item
            if len(kept) > 1:
                sections.append("\n".join(kept))
                used_tokens += block_toks

        header_items: t.List[str] = []
        imports = self._prefix_struct.get("imports") or []
        if imports:
            header_items.append(" ".join(imports[:8]))
        for s in self._prefix_struct.get("open_scopes") or []:
            header_items.append(s)
        for m in (self._prefix_struct.get("modules") or [])[:6]:
            header_items.append(m)
        for n in (self._prefix_struct.get("notations") or [])[:6]:
            header_items.append(n)
        for sl in (self._prefix_struct.get("active_section_lines") or [])[:12]:
            header_items.append(sl)
        for lt in (self._prefix_struct.get("ltacs") or [])[:4]:
            header_items.append(lt)

        add_block(
            "=== Active File Header ===",
            header_items,
            min(250, int(token_budget * 0.18)),
        )

        def_scored: t.List[t.Tuple[float, str, str]] = []
        for dname, dtext in self._env_definitions_map.items():
            d_ids = _extract_identifiers_from_text(dtext)
            direct_hit = 10.0 if (dname in goal_ids or dname in all_ids) else 0.0
            overlap = len(d_ids & goal_ids) * 2.0 + len(d_ids & all_ids) * 0.5
            score = direct_hit + overlap - 0.0005 * len(dtext)
            def_scored.append((score, dname, dtext))
        def_scored.sort(key=lambda x: (-x[0], x[1]))
        def_items = [
            dtext for sc, _dn, dtext in def_scored if sc > 0 or len(def_scored) <= 8
        ]
        if not def_items:
            def_items = [dtext for _sc, _dn, dtext in def_scored[:8]]

        rem = max(0, token_budget - used_tokens)
        add_block(
            "=== Relevant Definitions ===",
            def_items,
            min(750, int(rem * 0.50)),
        )

        prec_lemmas = self._prefix_struct.get("preceding_lemmas") or []
        n_prec = len(prec_lemmas)
        lem_scored: t.List[t.Tuple[float, int, str]] = []
        for idx, (_lname, lstmt) in enumerate(prec_lemmas):
            l_ids = _extract_identifiers_from_text(lstmt)
            overlap = len(l_ids & goal_ids) * 3.0 + len(l_ids & all_ids) * 1.0
            dist_from_end = n_prec - 1 - idx
            recency = (
                4.0
                if dist_from_end < 6
                else (1.5 if dist_from_end < 15 else 0.0)
            )
            score = overlap + recency - 0.001 * len(lstmt)
            lem_scored.append((score, idx, " ".join(lstmt.split())))
        lem_scored.sort(key=lambda x: (-x[0], -x[1]))

        rem = max(0, token_budget - used_tokens)
        add_block(
            "=== Relevant Preceding Lemmas (Statements Only) ===",
            [s for _sc, _idx, s in lem_scored[:16]],
            rem,
        )

        return "\n\n".join(sections) if sections else "(none)"

    def _proven_context_statements_only(self, max_tokens: int) -> str:
        stmts = self.proven_context.get_lemma_statements()
        if not stmts:
            return "(none)"
        kept: t.List[str] = []
        used = 0
        for st in reversed(stmts):
            clean = " ".join(st.strip().split())
            if not clean.endswith("."):
                clean += "."
            t_st = self._gpt4_token_count(clean + "\n")
            if kept and used + t_st > max_tokens:
                break
            kept.append(clean)
            used += t_st
        return "\n".join(reversed(kept)) if kept else "(none)"

    def _build_budgeted_prompt(self, goal: Goal, template: str) -> str:
        ancestor_goals = self.stack.get_ancestor_goals(max_count=10)
        ancestor_context = (
            "\n".join([f"- {g}" for g in ancestor_goals])
            if ancestor_goals
            else "(none)"
        )
        proof_state = self._format_intros_state_for_prompt(goal.statement)
        scope_notes = self._build_scope_and_section_notes()
        verified_api_full = self._get_verified_api_context(goal.statement)

        prompt_budget = int(
            getattr(
                self.config,
                "decompose_prompt_max_tokens",
                self._DEFAULT_DECOMPOSE_PROMPT_MAX_TOKENS,
            )
        )
        proven_ctx_cap = int(
            getattr(
                self.config,
                "proven_context_max_tokens",
                self._DEFAULT_PROVEN_CONTEXT_MAX_TOKENS,
            )
        )

        base_kwargs: t.Dict[str, t.Any] = {
            "coq_definitions": "",
            "proven_context": "",
            "verified_api_context": "",
            "target_statement": goal.statement,
            "ancestor_goals": ancestor_context,
            "proof_state": proof_state,
            "coq_runtime_profile": self.coq_runtime_profile.render_for_prompt(),
            "scope_and_section_notes": scope_notes,
            "goal_depth": goal.depth,
        }

        scaffold_tokens = self._gpt4_token_count(template.format(**base_kwargs))
        rem_total = max(400, prompt_budget - scaffold_tokens - 40)

        pc_budget = min(400, proven_ctx_cap, int(rem_total * 0.20))
        proven_ctx = self._proven_context_statements_only(pc_budget)
        pc_used = self._gpt4_token_count(proven_ctx)
        rem_after_pc = max(300, rem_total - pc_used)

        api_budget = min(450, int(rem_after_pc * 0.28))
        api_lines = verified_api_full.splitlines()
        api_kept: t.List[str] = []
        api_used = 0
        for ln in api_lines:
            tl = self._gpt4_token_count(ln + "\n")
            if api_kept and api_used + tl > api_budget:
                break
            api_kept.append(ln)
            api_used += tl
        verified_api = "\n".join(api_kept).strip() or "(none)"
        rem_for_defs = max(300, rem_after_pc - api_used)

        coq_defs = self._build_dynamic_project_context(
            goal.statement, token_budget=rem_for_defs
        )
        if goal.depth == 0:
            self.project_context = coq_defs

        base_kwargs["proven_context"] = proven_ctx
        base_kwargs["verified_api_context"] = verified_api
        base_kwargs["coq_definitions"] = coq_defs

        return template.format(**base_kwargs)

    def _load_difficulty_model(self) -> None:
        path_raw = getattr(self.config, "difficulty_model_path", None)
        if not path_raw:
            self._difficulty_model = None
            self._difficulty_model_path = None
            return

        repo_root = Path(__file__).resolve().parents[3]
        p = Path(str(path_raw)).expanduser()

        candidates: t.List[Path] = [p]
        if not p.is_absolute():
            candidates.append(repo_root / p)

        chosen: t.Optional[Path] = None
        for c in candidates:
            if c.exists():
                chosen = c
                break

        if chosen is None:
            LOGGER.warning(f"Difficulty model file not found: {path_raw}")
            self._difficulty_model = None
            self._difficulty_model_path = None
            return

        try:
            with open(chosen, "r", encoding="utf-8") as f:
                model = json.load(f)

            if not isinstance(model, dict) or "weights" not in model:
                raise ValueError("invalid model json: missing 'weights'")

            fv = int(model.get("feature_version", -1))
            if fv != WLEARN_FEATURE_VERSION:
                LOGGER.warning(
                    f"Difficulty model feature_version={fv} != code FEATURE_VERSION={WLEARN_FEATURE_VERSION}; "
                    "scores may degrade."
                )

            self._difficulty_model = t.cast(t.Dict[str, t.Any], model)
            self._difficulty_model_path = chosen
            LOGGER.info(f"Loaded difficulty model: {chosen}")
        except Exception as e:
            LOGGER.warning(
                f"Failed to load difficulty model from {chosen}: {type(e).__name__}: {e}"
            )
            self._difficulty_model = None
            self._difficulty_model_path = None

    @staticmethod
    def _normalize_stmt_key(stmt: str) -> str:
        return re.sub(r"\s+", " ", (stmt or "")).strip()

    def _make_node_id(self, goal: Goal) -> str:
        base = f"{self.example.name}|{goal.depth}|{self._normalize_stmt_key(goal.statement)}"
        return hashlib.sha1(base.encode("utf-8")).hexdigest()

    def _make_candidate_id(
        self, node_id: str, response_idx: int, attempt_num: int
    ) -> str:
        return f"{node_id}|r{response_idx}|a{attempt_num}"

    def _trace_write_jsonl(
        self, path: t.Optional[Path], payload: t.Dict[str, t.Any]
    ) -> None:
        if not self._trace_enabled or path is None:
            return
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
        except Exception as e:
            LOGGER.warning(f"Trace write failed: {type(e).__name__}: {e}")

    def _trace_log_node(self, goal: Goal) -> str:
        node_id = self._make_node_id(goal)
        if node_id in self._trace_nodes_seen:
            return node_id
        self._trace_nodes_seen.add(node_id)

        intros_state: t.Optional[t.Dict[str, t.Any]] = None
        intros_state_attempts: t.Optional[int] = None
        intros_state_error: t.Optional[str] = None
        intros_state_transient: t.Optional[bool] = None

        if self._trace_write_intros_state:
            intros_state = self._get_intros_proof_state(goal.statement)
            meta = (
                self._intros_state_meta_cache.get(
                    self._normalize_stmt_key(goal.statement)
                )
                or {}
            )
            intros_state_attempts = t.cast(t.Optional[int], meta.get("attempts"))
            intros_state_error = t.cast(t.Optional[str], meta.get("last_error"))
            intros_state_transient = t.cast(t.Optional[bool], meta.get("transient"))

        payload = {
            "record_type": "node",
            "run_id": self._trace_run_id,
            "example_name": self.example.name,
            "node_id": node_id,
            "depth": goal.depth,
            "goal_statement": goal.statement,
            "intros_state": intros_state,
            "intros_state_attempts": intros_state_attempts,
            "intros_state_error": intros_state_error,
            "intros_state_transient": intros_state_transient,
        }
        self._trace_write_jsonl(self._trace_nodes_path, payload)
        return node_id

    def _trace_log_candidate(
        self,
        *,
        node_id: str,
        goal: Goal,
        response_idx: int,
        attempt_num: int,
        raw_request: t.Optional[t.Dict[str, t.Any]],
        raw_response: str,
        lemmas: t.List[t.Tuple[str, str]],
        target_pair: t.Optional[t.Tuple[str, str]],
        is_valid: bool,
        verify_error: t.Optional[str],
        candidate_source: t.Optional[str] = None,
    ) -> str:
        candidate_id = self._make_candidate_id(node_id, response_idx, attempt_num)
        lemma_payload = [stmt for stmt, _ in lemmas]
        target_stmt = target_pair[0] if target_pair else None
        target_proof = target_pair[1] if target_pair else None

        lemma_intros_states: t.Optional[t.List[t.Dict[str, t.Any]]] = None
        if self._trace_write_intros_state and is_valid:
            lemma_intros_states = []
            for stmt, _ in lemmas:
                ist = self._get_intros_proof_state(stmt)
                meta = (
                    self._intros_state_meta_cache.get(self._normalize_stmt_key(stmt))
                    or {}
                )
                lemma_intros_states.append(
                    {
                        "statement": stmt,
                        "intros_state": ist,
                        "intros_state_attempts": meta.get("attempts"),
                        "intros_state_error": meta.get("last_error"),
                        "intros_state_transient": meta.get("transient"),
                    }
                )

        payload = {
            "record_type": "candidate",
            "run_id": self._trace_run_id,
            "example_name": self.example.name,
            "node_id": node_id,
            "candidate_id": candidate_id,
            "depth": goal.depth,
            "response_idx": response_idx,
            "attempt_num": attempt_num,
            "raw_request": raw_request,
            "raw_response": raw_response,
            "lemmas": lemma_payload,
            "target_stmt": target_stmt,
            "target_proof": target_proof,
            "is_valid": bool(is_valid),
            "verify_error": verify_error,
            "lemma_intros_states": lemma_intros_states,
            "candidate_source": candidate_source,
        }
        self._trace_write_jsonl(self._trace_candidates_path, payload)
        return candidate_id

    def _trace_log_candidate_scores(
        self,
        *,
        node_id: str,
        response_idx: int,
        attempt_num: int,
        scores: t.Dict[str, t.Any],
    ) -> None:
        candidate_id = self._make_candidate_id(node_id, response_idx, attempt_num)
        payload = {
            "record_type": "score",
            "run_id": self._trace_run_id,
            "example_name": self.example.name,
            "node_id": node_id,
            "candidate_id": candidate_id,
            "response_idx": response_idx,
            "attempt_num": attempt_num,
            "scores": scores,
        }
        self._trace_write_jsonl(self._trace_candidates_path, payload)

    def _trace_log_candidate_outcome(
        self,
        *,
        node_id: str,
        response_idx: int,
        attempt_num: int,
        cand_idx: int,
        success: bool,
        try_all_topb: bool,
        note: t.Optional[str] = None,
    ) -> None:
        if not self._trace_enabled:
            return

        candidate_id = self._make_candidate_id(node_id, response_idx, attempt_num)
        payload = {
            "record_type": "outcome",
            "run_id": self._trace_run_id,
            "example_name": self.example.name,
            "node_id": node_id,
            "candidate_id": candidate_id,
            "response_idx": response_idx,
            "attempt_num": attempt_num,
            "cand_idx": int(cand_idx),
            "success": bool(success),
            "try_all_topb": bool(try_all_topb),
            "note": note,
        }
        self._trace_write_jsonl(self._trace_candidates_path, payload)

    @staticmethod
    def _rewrite_stmt_with_fresh_name(stmt: str, fresh_name: str) -> str:
        if not stmt:
            return stmt
        m = re.match(
            r"^\s*(Lemma|Theorem|Corollary|Proposition|Fact|Example|Remark)\s+([A-Za-z_][A-Za-z0-9_']*)",
            stmt,
            flags=re.DOTALL,
        )
        if not m:
            return stmt
        name_start, name_end = m.span(2)
        return stmt[:name_start] + fresh_name + stmt[name_end:]

    def _format_intros_state_for_prompt(self, statement: str) -> str:
        ist = self._get_intros_proof_state(statement)
        if ist is None:
            return "(unavailable)"

        hyps = t.cast(t.List[str], ist.get("hyps") or [])
        goal = str(ist.get("goal") or "")
        num_goals = int(ist.get("num_goals") or 0)
        goals = t.cast(t.List[str], ist.get("goals") or [])

        parts: t.List[str] = [f"num_goals: {num_goals}", "hypotheses:"]
        if hyps:
            parts.extend([f"- {h}" for h in hyps])
        else:
            parts.append("- (none)")

        parts.append("goal:")
        parts.append(goal if goal else "(empty)")

        if goals and len(goals) > 1:
            parts.append("all_goals:")
            for i, g in enumerate(goals, 1):
                parts.append(f"- [{i}] {g}")

        return "\n".join(parts)

    def _build_llm_messages(
        self,
        prompt: str,
        *,
        response_mode: t.Literal["blocks", "proof"] = "blocks",
    ) -> t.List[ChatMessage]:
        system_prompt = (
            _PURE_PROOF_SYSTEM_PROMPT
            if response_mode == "proof"
            else _CHAT_SYSTEM_PROMPT
        )
        return [
            SystemMessage(content=system_prompt),
            UserMessage(content=prompt),
        ]

    def _build_llm_raw_request(
        self,
        *,
        prompt: str,
        cfg: OpenaiChatPromptConfig,
        source: t.Optional[str] = None,
    ) -> t.Dict[str, t.Any]:
        messages = self._build_llm_messages(prompt)
        effective_max_tokens = int(
            os.environ.get("OPENROUTER_MAX_TOKENS")
            or os.environ.get("LLM_MAX_TOKENS")
            or getattr(cfg, "max_tokens", 0)
        )
        return {
            "source": source,
            "messages": [m.openai_dict() for m in messages],
            "chat_config": {
                "model": cfg.model,
                "max_tokens": effective_max_tokens,
                "temperature": float(getattr(cfg, "temperature", 0.0)),
                "top_p": float(getattr(cfg, "top_p", 1.0)),
                "n": int(getattr(cfg, "n", 1)),
            },
            "reasoning": os.environ.get("OPENROUTER_REASONING"),
        }

    def _remaining_request_budget(self) -> t.Optional[int]:
        if self.max_requests_per_example is None:
            return None
        return max(
            0, int(self.max_requests_per_example) - int(self._request_budget_used)
        )

    def _consume_request_budget(self, required_requests: int, *, reason: str) -> bool:
        required = max(0, int(required_requests))
        if required == 0:
            return True

        if self.max_requests_per_example is None:
            self._request_budget_used += required
            return True

        remaining = self._remaining_request_budget() or 0
        if remaining < required:
            self._request_budget_exhausted = True
            LOGGER.warning(
                "LLM request budget exhausted",
                extra={
                    "required": required,
                    "remaining": remaining,
                    "used": self._request_budget_used,
                    "budget": self.max_requests_per_example,
                    "reason": reason,
                },
            )
            print(
                f"  Request budget exhausted: need {required}, remaining {remaining} "
                f"(used={self._request_budget_used}/{self.max_requests_per_example})"
            )
            return False

        self._request_budget_used += required
        return True

    def _chat_code_with_tool_fallback(
        self,
        prompt: str,
        cfg: OpenaiChatPromptConfig,
        *,
        response_mode: t.Literal["blocks", "proof"] = "blocks",
    ) -> t.Tuple[t.List[str], Usage]:
        req_cost = max(1, int(getattr(cfg, "n", 1) or 1))
        effective_cfg = cfg
        if self.max_requests_per_example is not None:
            remaining = self._remaining_request_budget() or 0
            if remaining <= 0:
                self._request_budget_exhausted = True
                return [], Usage(name="request_budget_exhausted")
            if req_cost > remaining:
                req_cost = remaining
                effective_cfg = dataclass_replace(cfg, n=req_cost)

        if not self._consume_request_budget(
            req_cost, reason=f"chat:{getattr(effective_cfg, 'model', '')}"
        ):
            return [], Usage(name="request_budget_exhausted")

        messages = self._build_llm_messages(prompt, response_mode=response_mode)
        assistant_msgs, usage = chat(messages, effective_cfg)
        return [m.content for m in assistant_msgs], usage

    def _get_intros_proof_state(
        self, lemma_statement: str
    ) -> t.Optional[t.Dict[str, t.Any]]:
        cache_key = self._normalize_stmt_key(lemma_statement)
        if cache_key in self._intros_state_cache:
            return self._intros_state_cache.get(cache_key)

        max_retries = max(int(getattr(self, "_coq_call_max_retries", 3)), 1)
        last_error: t.Optional[str] = None
        last_transient: bool = False

        for attempt_idx in range(max_retries):
            snapshot: t.Optional[t.Dict[str, t.Any]] = None
            try:
                temp_coq = self._get_or_create_verifier_coq()

                script_parts: t.List[str] = []
                context_script = self.proven_context.get_context_script()
                if context_script:
                    script_parts.append(_admit_proofs(context_script))

                self._intros_difficulty_runs += 1
                fresh_name = f"__ai4coq_difficulty_tmp__{self._intros_difficulty_runs}"
                stmt = self._rewrite_stmt_with_fresh_name(
                    lemma_statement.strip(), fresh_name
                )
                if not stmt.endswith("."):
                    stmt += "."
                script_parts.extend([stmt, "Proof.", "repeat intro.", "Abort."])

                full_script = "\n\n".join(script_parts)
                run_iterator = temp_coq.run_code_iter(full_script)

                retry_this_attempt = False
                while True:
                    cmd, _line, ctx = next(run_iterator)
                    if isinstance(ctx, CoqError):
                        err_msg = str(getattr(ctx, "message", "") or "")
                        err_tok = str(getattr(ctx, "token", "") or "")
                        last_error = f"CoqError: {err_msg} | token: {err_tok}"

                        transient = self._is_transient_serapi_failure(
                            err_msg
                        ) or self._is_transient_serapi_failure(err_tok)
                        last_transient = bool(transient)

                        if transient and attempt_idx < max_retries - 1:
                            retry_this_attempt = True
                            self._teardown_verifier_coq()
                            time.sleep(0.2 * (attempt_idx + 1))
                            break

                        self._intros_state_cache[cache_key] = None
                        self._intros_state_meta_cache[cache_key] = {
                            "attempts": attempt_idx + 1,
                            "last_error": last_error,
                            "transient": bool(transient),
                        }
                        return None

                    if cmd.strip() == "repeat intro.":
                        pc = getattr(temp_coq, "proof_context", None)
                        fg: t.List[t.Any] = []
                        try:
                            fg = (
                                list(getattr(pc, "fg_goals", []) or [])
                                if pc is not None
                                else []
                            )
                        except Exception:
                            fg = []

                        num_goals = int(len(fg))
                        if not fg:
                            snapshot = {
                                "hyps": [],
                                "goal": "",
                                "num_goals": num_goals,
                                "goals": [],
                            }
                        else:
                            goals_txt = [
                                str(getattr(gobj, "goal", "") or "") for gobj in fg
                            ]
                            obl = fg[0]
                            hyps = list(getattr(obl, "hypotheses", []) or [])
                            goal_txt = str(getattr(obl, "goal", "") or "")
                            snapshot = {
                                "hyps": hyps,
                                "goal": goal_txt,
                                "num_goals": num_goals,
                                "goals": goals_txt,
                            }

                if retry_this_attempt:
                    continue

            except StopIteration:
                if snapshot is not None:
                    self._intros_state_cache[cache_key] = snapshot
                self._intros_state_meta_cache[cache_key] = {
                    "attempts": attempt_idx + 1,
                    "last_error": None,
                    "transient": False,
                }
                return snapshot
            except Exception as e:
                if _is_per_example_timeout(e):
                    raise
                last_error = f"Exception: {type(e).__name__}: {e}"
                transient = self._is_transient_serapi_failure(
                    str(e)
                ) or self._is_coq_call_exception(e)
                last_transient = bool(transient)

                if transient and attempt_idx < max_retries - 1:
                    self._teardown_verifier_coq()
                    time.sleep(0.2 * (attempt_idx + 1))
                    continue

                self._intros_state_cache[cache_key] = None
                self._intros_state_meta_cache[cache_key] = {
                    "attempts": attempt_idx + 1,
                    "last_error": last_error,
                    "transient": bool(transient),
                }
                return None

        self._intros_state_cache[cache_key] = None
        self._intros_state_meta_cache[cache_key] = {
            "attempts": max_retries,
            "last_error": last_error,
            "transient": bool(last_transient),
        }
        return None

    @staticmethod
    def _count_re(pattern: str, text: str) -> int:
        if not text:
            return 0
        return len(re.findall(pattern, text))

    def _difficulty_heuristic_from_intros_state(self, lemma_statement: str) -> int:
        ist = self._get_intros_proof_state(lemma_statement)
        if ist is None:
            return int(estimate_lemma_difficulty(lemma_statement))

        hyps = t.cast(t.List[str], ist.get("hyps") or [])
        goal = str(ist.get("goal") or "")

        hyps_text = "\n".join(hyps)
        combined_text = f"{hyps_text}\n\n{goal}"

        num_hyps = len(hyps)
        hyp_total_len = sum(len(h) for h in hyps)
        goal_len = len(goal or "")

        exists_goal = self._count_re(r"\b(?:exists|ex)\b|∃", goal)
        exists_hyps = self._count_re(r"\b(?:exists|ex)\b|∃", hyps_text)
        forall_left = self._count_re(r"\bforall\b(?!\s+_)|∀", goal)
        match_fix_let = self._count_re(r"\b(?:match|fix|let)\b", combined_text)

        logic_ops = self._count_re(
            r"/\\|\\/|->|~|<->|∧|∨|→|¬|↔", combined_text
        ) + self._count_re(r"\b(?:and|or|not|iff)\b|\bforall\s+_\s*:", combined_text)

        eq_count = self._count_re(
            r"(?<![<>:])=(?![>])|\b(?:Logic\.)?eq\b", combined_text
        )
        lt_count = self._count_re(
            r"<(?![=>])|\b(?:(?:Nat|Pos|N|Z)\.)?lt\b|\bRlt\b", combined_text
        )
        gt_count = self._count_re(
            r"(?<![-=])>(?!=)|\b(?:(?:Nat|Pos|N|Z)\.)?gt\b|\bRgt\b", combined_text
        )
        le_count = self._count_re(
            r"<=|≤|\b(?:(?:Nat|Pos|N|Z)\.)?le\b|\bRle\b", combined_text
        )
        ge_count = self._count_re(
            r">=|≥|\b(?:(?:Nat|Pos|N|Z)\.)?ge\b|\bRge\b", combined_text
        )
        ne_count = self._count_re(r"<>|≠", combined_text)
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
            mapset_tokens += self._count_re(pat, combined_text)

        g = (goal or "").strip()
        is_contra_goal = (
            g == "False"
            or g.startswith("~")
            or g.startswith("¬")
            or bool(re.match(r"^not(?:\s|\()", g))
            or ("-> False" in g)
            or ("→ False" in g)
            or bool(re.search(r"\bforall\s+_\s*:[^,]*,\s*False\b", g))
        )

        score = 0
        score += 2 * num_hyps
        score += goal_len // 80
        score += hyp_total_len // 200
        score += 8 * exists_goal
        score += 4 * exists_hyps
        score += 3 * forall_left
        score += 3 * match_fix_let
        score += 2 * mapset_tokens
        score += 1 * cmp_ops
        score += 1 * logic_ops

        if is_contra_goal:
            score -= 5

        return max(int(score), 0)

    def _difficulty_from_intros_state(self, lemma_statement: str) -> float:
        cache_key = self._normalize_stmt_key(lemma_statement)
        cached = self._intros_difficulty_cache.get(cache_key)
        if cached is not None:
            return float(cached)

        model = self._difficulty_model
        if not model:
            score0 = float(self._difficulty_heuristic_from_intros_state(lemma_statement))
            self._intros_difficulty_cache[cache_key] = score0
            return score0

        try:
            ist = self._get_intros_proof_state(lemma_statement)
            feats = extract_sublemma_features(lemma_statement, ist)
            score = score_sublemma_features(feats, model)
            self._intros_difficulty_cache[cache_key] = float(score)
            return float(score)
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            LOGGER.warning(
                f"Learned difficulty scoring failed; fallback to heuristic: {type(e).__name__}: {e}"
            )
            score0 = float(self._difficulty_heuristic_from_intros_state(lemma_statement))
            self._intros_difficulty_cache[cache_key] = score0
            return score0

    def _verify_proof(
        self,
        goal: Goal,
        proof: str,
        setup_commands: t.Optional[t.List[str]] = None,
        prerequisite_lemmas: t.Optional[t.List[t.Tuple[str, str]]] = None,
    ) -> t.Tuple[bool, str, t.Optional[object]]:
        if "admit." in proof.lower() or "admit " in proof.lower():
            LOGGER.error(f"Proof contains 'admit': {proof[:100]}...")
            return False, "Proof contains 'admit.'", None

        if not self.config.enable_hammer:
            low = proof.lower()
            if (
                "hammer." in low
                or "from hammer require import" in low
                or "set hammer" in low
            ):
                return False, "Hammer is disabled (candidate proof contains hammer)", None

        max_retries = max(int(getattr(self, "_coq_call_max_retries", 3)), 1)
        last_msg: t.Optional[str] = None

        for attempt_idx in range(max_retries):
            try:
                temp_coq = self._get_or_create_verifier_coq()
                self._verifier_runs += 1

                script_parts: t.List[str] = []
                if setup_commands:
                    script_parts.extend(
                        [cmd.strip() for cmd in setup_commands if cmd.strip()]
                    )

                context_script = self.proven_context.get_context_script()
                if context_script:
                    script_parts.append(_admit_proofs(context_script))

                if prerequisite_lemmas:
                    for stmt, lemma_proof in prerequisite_lemmas:
                        clean_stmt = stmt.strip()
                        if not clean_stmt.endswith("."):
                            clean_stmt += "."
                        script_parts.append(clean_stmt)
                        script_parts.append(lemma_proof.strip())

                clean_stmt = goal.statement.strip()
                if not clean_stmt.endswith("."):
                    clean_stmt += "."
                script_parts.append(clean_stmt)
                script_parts.append(proof.strip())

                full_script = "\n\n".join(script_parts)

                hammer_reconstruction: t.Optional[str] = None
                hammer_feedback_strings: t.List[str] = []
                self._last_hammer_reconstruction = None

                result: t.Optional[object] = None
                run_iterator = temp_coq.run_code_iter(full_script)
                retry_this_attempt = False
                try:
                    while True:
                        cmd, _line, ctx = next(run_iterator)

                        if isinstance(ctx, CoqError):
                            msg = f"Coq error: {ctx.message}, token: {ctx.token}"
                            msg = self._append_failure_proof_state(msg, ctx.context)

                            if os.environ.get("COQ_SERAPI_DIAG", "").strip() not in (
                                "",
                                "0",
                                "false",
                                "False",
                            ):
                                if cmd.strip().lower() == "hammer.":
                                    try:
                                        if not hammer_feedback_strings:
                                            hammer_feedback_strings = (
                                                temp_coq.get_feedback_debug_strings()
                                            )
                                        if hammer_reconstruction is None:
                                            fbs = temp_coq.get_feedbacks()
                                            for fb in fbs:
                                                reco = fb.hammer_reconstruction_tactic()
                                                if reco:
                                                    hammer_reconstruction = reco
                                                    break
                                    except Exception:
                                        pass
                                if hammer_reconstruction:
                                    msg += f" | hammer_reconstruction={hammer_reconstruction}"
                                if hammer_feedback_strings:
                                    msg += f" | hammer_feedback_excerpt={hammer_feedback_strings[:10]}"

                            is_ltac_timeout = bool(
                                re.match(
                                    r"^\s*timeout\s+\d+",
                                    str(getattr(ctx, "token", "") or "").strip(),
                                )
                            )
                            if (
                                not is_ltac_timeout
                                and self._is_transient_serapi_failure(msg)
                                and attempt_idx < max_retries - 1
                            ):
                                last_msg = msg
                                retry_this_attempt = True
                                self._teardown_verifier_coq()
                                time.sleep(0.2 * (attempt_idx + 1))
                                break

                            if attempt_idx > 0:
                                msg = f"coq_retry={attempt_idx + 1}/{max_retries} | {msg}"
                            return False, msg, ctx

                        if cmd.strip().lower() == "hammer.":
                            fbs = temp_coq.get_feedbacks()
                            for fb in fbs:
                                reco = fb.hammer_reconstruction_tactic()
                                if reco:
                                    hammer_reconstruction = reco
                                    break
                            hammer_feedback_strings = (
                                temp_coq.get_feedback_debug_strings()
                            )
                except StopIteration as e:
                    result = e.value

                if retry_this_attempt:
                    continue

                if temp_coq.proof_context and len(temp_coq.proof_context.all_goals) > 0:
                    remaining = len(temp_coq.proof_context.all_goals)
                    msg = f"Incomplete proof: {remaining} goal(s) remaining"
                    msg = self._append_failure_proof_state(msg, temp_coq.proof_context)
                    if os.environ.get("COQ_SERAPI_DIAG", "").strip() not in (
                        "",
                        "0",
                        "false",
                        "False",
                    ):
                        if hammer_reconstruction:
                            msg += f" | hammer_reconstruction={hammer_reconstruction}"
                        if hammer_feedback_strings:
                            msg += f" | hammer_feedback_excerpt={hammer_feedback_strings[:10]}"

                    if (
                        self._is_transient_serapi_failure(msg)
                        and attempt_idx < max_retries - 1
                    ):
                        last_msg = msg
                        self._teardown_verifier_coq()
                        time.sleep(0.2 * (attempt_idx + 1))
                        continue

                    if attempt_idx > 0:
                        msg = f"coq_retry={attempt_idx + 1}/{max_retries} | {msg}"
                    return False, msg, result

                self._last_hammer_reconstruction = hammer_reconstruction

                msg = "Proof verified successfully"
                if os.environ.get("COQ_SERAPI_DIAG", "").strip() not in (
                    "",
                    "0",
                    "false",
                    "False",
                ):
                    if hammer_reconstruction:
                        msg += f" | hammer_reconstruction={hammer_reconstruction}"

                if attempt_idx > 0:
                    msg = f"coq_retry={attempt_idx + 1}/{max_retries} | {msg}"
                return True, msg, result

            except Exception as e:
                if _is_per_example_timeout(e):
                    raise
                is_transient = self._is_transient_serapi_failure(
                    str(e)
                ) or self._is_coq_call_exception(e)
                msg = f"Verification exception: {type(e).__name__}: {e}"

                if is_transient and attempt_idx < max_retries - 1:
                    last_msg = msg
                    self._teardown_verifier_coq()
                    time.sleep(0.2 * (attempt_idx + 1))
                    continue

                self._teardown_verifier_coq()
                if attempt_idx > 0:
                    msg = f"coq_retry={attempt_idx + 1}/{max_retries} | {msg}"
                return False, msg, None

        return False, f"Verification exception: {last_msg or 'unknown'}", None

    @staticmethod
    def _append_failure_proof_state(
        message: str, proof_context: t.Optional[object]
    ) -> str:
        if proof_context is None:
            return message
        try:
            rendered = proof_context_to_str(proof_context).strip()
        except Exception:
            return message
        if not rendered or rendered == "No proof context.":
            return message
        rendered = rendered[:4000]
        return (
            f"{message}\n\n"
            "Proof state immediately before the failing command:\n"
            f"{rendered}"
        )

    def _is_transient_serapi_failure(self, message: str) -> bool:
        m = (message or "").lower()
        transient_markers = [
            "symbol('answer')",
            "symbol('ack')",
            "badresponse",
            "coqanomaly",
            "timing out",
            "timeout",
            "command timed out",
            "user interrupt",
            "_queue.empty",
        ]
        return any(x in m for x in transient_markers)

    def _is_coq_call_exception(self, e: BaseException) -> bool:
        if _is_per_example_timeout(e):
            return False
        if isinstance(
            e,
            (
                BrokenPipeError,
                ConnectionResetError,
                EOFError,
                TimeoutError,
                ChildProcessError,
            ),
        ):
            return True

        msg = str(e).lower()
        if isinstance(e, OSError):
            if any(
                x in msg
                for x in [
                    "broken pipe",
                    "connection reset",
                    "no such process",
                    "bad file descriptor",
                    "eof",
                ]
            ):
                return True

        return self._is_transient_serapi_failure(msg)

    def _try_hammer(self, goal: Goal) -> t.Tuple[bool, str]:
        LOGGER.info(f"Trying Hammer (depth {goal.depth}): {goal.statement[:60]}...")
        strategy = "Proof.\n hammer.\nQed."
        strategy_start = time.time()
        try:
            max_transient_retries = 2
            retry_backoff = 0.2
            success = False
            message = ""

            for attempt in range(max_transient_retries + 1):
                setup_commands: t.List[str] = []
                if not getattr(self, "_hammer_preamble_loaded", False):
                    setup_commands.extend(hammer_import_commands())
                setup_commands.extend(
                    [
                        "Set Hammer Debug.",
                        f"Set Hammer ATPLimit {self.config.hammer_timeout}.",
                    ]
                )

                success, message, _ = self._verify_proof(
                    goal, strategy, setup_commands
                )
                if success:
                    break
                if self._is_transient_serapi_failure(message):
                    LOGGER.warning(
                        f"Hammer transient serapi failure (attempt {attempt + 1}/{max_transient_retries + 1}): {message[:200]}"
                    )
                    self._teardown_verifier_coq()
                    time.sleep(retry_backoff * (attempt + 1))
                    continue
                break

            strategy_elapsed = time.time() - strategy_start
            if success:
                LOGGER.info(f"Hammer succeeded! (took {strategy_elapsed:.1f}s)")
                print(f"  Hammer succeeded ({strategy_elapsed:.1f}s)")
                reco = (
                    getattr(self, "_last_hammer_reconstruction", None) or ""
                ).strip()
                if reco and reco.lower() != "hammer.":
                    if not reco.endswith("."):
                        reco += "."
                    reco_proof = f"Proof.\n {reco}\nQed."
                    reco_ok, reco_msg, _ = self._verify_proof(goal, reco_proof)
                    if reco_ok:
                        return True, reco_proof
                    LOGGER.warning(
                        f"Hammer reconstruction failed replay verification; keeping hammer proof: {reco_msg[:160]}"
                    )
                return True, strategy

            is_timeout = any(
                keyword in message.lower()
                for keyword in ("timeout", "time limit", "timed out", "hammer failed")
            )
            failure_msg = "Hammer timeout" if is_timeout else message
            print(f"    - {failure_msg[:180]}")
            LOGGER.warning(f"Hammer failed: {failure_msg[:180]}")
            return False, failure_msg
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            failure_msg = f"Exception - {str(e)[:150]}"
            print(f"    - {failure_msg}")
            LOGGER.warning(f"Hammer failed: {failure_msg}")
            return False, failure_msg

    def _try_refine_candidate_proof(
        self,
        goal: Goal,
        error_message: str,
        prerequisite_lemmas: t.Optional[t.List[t.Tuple[str, str]]] = None,
    ) -> t.Optional[str]:
        if not self.config.enable_refinement or not self.refinement_template:
            return None
        if not goal.proof or not goal.proof.strip():
            return None

        self.refine_candidate_triggered += 1
        LOGGER.info("Attempting candidate-proof refinement...")
        print("  Attempting candidate-proof refinement...")

        context_script = self.proven_context.get_context_script() or ""
        context_with_admitted = (
            _admit_proofs(context_script).strip() if context_script.strip() else ""
        )

        stmt = (goal.statement or "").strip()
        if stmt and not stmt.endswith("."):
            stmt += "."

        dynamic_ctx = self._build_dynamic_project_context(
            goal.statement, token_budget=1400
        )

        parts: t.List[str] = []
        if dynamic_ctx.strip() and dynamic_ctx.strip() != "(none)":
            parts.append(dynamic_ctx.strip())
        if context_with_admitted:
            parts.append(context_with_admitted)
        if prerequisite_lemmas:
            for prereq_stmt, _ in prerequisite_lemmas:
                clean_prereq = (prereq_stmt or "").strip()
                if not clean_prereq:
                    continue
                if not clean_prereq.endswith("."):
                    clean_prereq += "."
                parts.extend([clean_prereq, "Proof. Admitted."])
        if stmt:
            parts.append(stmt)

        current_failed_proof = (goal.proof or "").strip()
        current_error = error_message

        max_attempts = max(
            1, int(getattr(self.config, "max_refinement_attempts", 1) or 1)
        )
        for _attempt in range(max_attempts):
            try:
                constructed_script = "\n\n".join(
                    [p for p in [*parts, current_failed_proof] if p.strip()]
                )
                proof_state = self._format_intros_state_for_prompt(goal.statement or "")
                prompt = self.refinement_template.format(
                    constructed_script=constructed_script,
                    proof_state=proof_state,
                    error_message=current_error,
                    failure_guidance=coq_failure_guidance(current_error),
                    coq_runtime_profile=self.coq_runtime_profile.render_for_prompt(),
                    verified_api_context=self._get_verified_api_context(goal.statement),
                )

                self.refine_candidate_llm_calls += 1
                responses, llm_usage = self._chat_code_with_tool_fallback(
                    prompt,
                    self.refinement_config,
                    response_mode="proof",
                )
                self.usage.add_child(llm_usage)
                if not responses:
                    continue

                refined_proof = (responses[0] or "").strip()
                refined_proof = re.sub(r"```coq\n?|```\n?", "", refined_proof).strip()
                refined_proof = re.sub(r"\*\*|__", "", refined_proof).strip()

                m_proof = _PROOF_SPLIT_RE.search(refined_proof)
                if not m_proof:
                    continue
                refined_proof = refined_proof[m_proof.start() :].strip()

                if not (
                    refined_proof.rstrip().endswith("Qed.")
                    or refined_proof.rstrip().endswith("Defined.")
                ):
                    continue

                ok, msg, _ = self._verify_proof(
                    goal,
                    refined_proof,
                    prerequisite_lemmas=prerequisite_lemmas,
                )
                if ok:
                    self.refine_candidate_succeeded += 1
                    LOGGER.info("Candidate-proof refinement succeeded")
                    print("  Candidate-proof refinement successful")
                    return refined_proof

                print(f"  Candidate-proof refinement verify failed: {msg[:120]}")
                current_failed_proof = refined_proof
                current_error = msg

            except Exception as e:
                if _is_per_example_timeout(e):
                    raise
                LOGGER.error(
                    f"Candidate-proof refinement error: {type(e).__name__}: {e}"
                )

        print("  Candidate-proof refinement gave up")
        return None

    def _auto_rename_colliding_lemmas(
        self,
        lemmas: t.List[t.Tuple[str, str]],
        target_pair: t.Tuple[str, str],
    ) -> t.Tuple[t.List[t.Tuple[str, str]], t.Tuple[str, str]]:
        used: t.Set[str] = set(getattr(self, "file_lemma_names", []) or [])
        proven_ctx = getattr(self, "proven_context", None)
        if proven_ctx is not None:
            for st, _ in proven_ctx.lemmas:
                nm = self._extract_lemma_name(st)
                if nm and nm != "unnamed":
                    used.add(nm)
        t_name = self._extract_lemma_name(target_pair[0])
        if t_name and t_name != "unnamed":
            used.add(t_name)

        new_lemmas = list(lemmas)
        t_stmt, t_proof = target_pair
        rename_counter = int(getattr(self, "_rename_counter", 0))

        for i in range(len(new_lemmas)):
            stmt_i, proof_i = new_lemmas[i]
            old_name = self._extract_decl_name_from_statement(stmt_i)
            if not old_name:
                continue
            if old_name in used:
                while True:
                    rename_counter += 1
                    fresh = f"{old_name}__qaux_{rename_counter}"
                    if fresh not in used:
                        break
                used.add(fresh)
                stmt_i = self._rename_decl_in_statement(stmt_i, old_name, fresh)
                proof_i = self._replace_ident_occurrences(proof_i, old_name, fresh)
                new_lemmas[i] = (stmt_i, proof_i)
                for j in range(i + 1, len(new_lemmas)):
                    sj, pj = new_lemmas[j]
                    new_lemmas[j] = (
                        self._replace_ident_occurrences(sj, old_name, fresh),
                        self._replace_ident_occurrences(pj, old_name, fresh),
                    )
                t_proof = self._replace_ident_occurrences(t_proof, old_name, fresh)
            else:
                used.add(old_name)

        self._rename_counter = rename_counter
        return new_lemmas, (t_stmt, t_proof)

    def _prune_unused_lemmas(
        self,
        lemmas: t.List[t.Tuple[str, str]],
        target_pair: t.Tuple[str, str],
    ) -> t.List[t.Tuple[str, str]]:
        if not lemmas:
            return lemmas
        names = [self._extract_decl_name_from_statement(st) for st, _ in lemmas]
        target_proof = target_pair[1] or ""
        needed: t.Set[int] = set()
        for i, nm in enumerate(names):
            if not nm:
                needed.add(i)
                continue
            pat = r"(?<![A-Za-z0-9_'])" + re.escape(nm) + r"(?![A-Za-z0-9_'])"
            if re.search(pat, target_proof):
                needed.add(i)

        changed = True
        while changed:
            changed = False
            for j in list(needed):
                stmt_j = lemmas[j][0] or ""
                for i in range(j):
                    if i in needed:
                        continue
                    nm = names[i]
                    if not nm:
                        needed.add(i)
                        changed = True
                        continue
                    pat = r"(?<![A-Za-z0-9_'])" + re.escape(nm) + r"(?![A-Za-z0-9_'])"
                    if re.search(pat, stmt_j):
                        needed.add(i)
                        changed = True

        return [lemmas[i] for i in sorted(needed)]

    def _llm_decompose(
        self, goal: Goal
    ) -> t.Optional[
        t.Tuple[
            t.List[t.Tuple[t.List[t.Tuple[str, str]], t.Tuple[str, str], int, int]],
            t.Tuple[str, str],
        ]
    ]:
        LOGGER.info(f"LLM decomposing (depth {goal.depth}): {goal.statement[:60]}...")
        rollout_count = self._get_rollout_count(goal)
        print(f"  LLM decomposing (rollout={rollout_count})...")

        decompose_prompt = self._build_budgeted_prompt(goal, self.decompose_template)
        direct_prompt = None
        if (
            bool(getattr(self.config, "use_direct_proof_prompt", False))
            and self.direct_proof_template
        ):
            direct_prompt = self._build_budgeted_prompt(
                goal, self.direct_proof_template
            )

        valid_candidates = []
        repair_candidates: t.List[t.Dict[str, t.Any]] = []

        for attempt in range(self.config.max_decomposition_attempts):
            LOGGER.info(
                f"Decomposition attempt {attempt + 1}/{self.config.max_decomposition_attempts}"
            )

            sources: t.List[t.Tuple[str, str, OpenaiChatPromptConfig]] = [
                (
                    "decompose",
                    decompose_prompt,
                    OpenaiChatPromptConfig(
                        model=self.config.model,
                        n=rollout_count,
                        temperature=self.config.temperature,
                    ),
                )
            ]

            if direct_prompt:
                direct_n = getattr(self.config, "direct_proof_rollout", None)
                direct_n = int(direct_n) if direct_n is not None else int(rollout_count)
                direct_temp = float(
                    getattr(self.config, "direct_proof_temperature", 0.4)
                )
                sources.append(
                    (
                        "direct",
                        direct_prompt,
                        OpenaiChatPromptConfig(
                            model=self.config.model,
                            n=max(1, direct_n),
                            temperature=direct_temp,
                        ),
                    )
                )

            total_expected = sum(cfg.n for _, _, cfg in sources)
            print(
                f"    - Attempting decomposition (attempt {attempt + 1}, decompose_n={rollout_count}, direct_n={sources[1][2].n if len(sources) > 1 else 0})..."
            )

            global_idx = 0
            try:
                for source_name, source_prompt, source_cfg in sources:
                    if self.max_requests_per_example is not None:
                        rem_req = self._remaining_request_budget() or 0
                        if rem_req <= 0:
                            self._request_budget_exhausted = True
                            break
                        if source_cfg.n > rem_req:
                            source_cfg = dataclass_replace(source_cfg, n=rem_req)

                    raw_request = None
                    if self._trace_enabled:
                        raw_request = self._build_llm_raw_request(
                            prompt=source_prompt,
                            cfg=source_cfg,
                            source=source_name,
                        )

                    responses, llm_usage = self._chat_code_with_tool_fallback(
                        source_prompt, source_cfg
                    )
                    self.usage.add_child(llm_usage)

                    for idx, response in enumerate(responses):
                        global_idx += 1
                        print(
                            f"    - Processing {source_name} response {idx + 1}/{len(responses)} (global {global_idx}/{total_expected})..."
                        )

                        lemmas, target_pair = self._parse_decomposition(response)

                        if self._trace_enabled and not target_pair:
                            node_id = self._trace_log_node(goal)
                            self._trace_log_candidate(
                                node_id=node_id,
                                goal=goal,
                                response_idx=global_idx,
                                attempt_num=attempt + 1,
                                raw_request=raw_request,
                                raw_response=response,
                                lemmas=lemmas,
                                target_pair=target_pair,
                                is_valid=False,
                                verify_error="parse_target_failed",
                                candidate_source=source_name,
                            )

                        if not target_pair:
                            print("    - Failed to parse target")
                            continue

                        lemmas, target_pair = self._auto_rename_colliding_lemmas(
                            lemmas, target_pair
                        )
                        pruned_lemmas = self._prune_unused_lemmas(lemmas, target_pair)

                        print(f"    - Parsed: {len(lemmas)} lemmas, 1 target")
                        if len(pruned_lemmas) < len(lemmas):
                            valid, msg = self._verify_decomposition(
                                pruned_lemmas,
                                target_pair,
                                goal.depth,
                                attempt * max(1, total_expected) + global_idx,
                                expected_target_statement=goal.statement,
                            )
                            if valid:
                                lemmas = pruned_lemmas
                            else:
                                valid, msg = self._verify_decomposition(
                                    lemmas,
                                    target_pair,
                                    goal.depth,
                                    attempt * max(1, total_expected) + global_idx,
                                    expected_target_statement=goal.statement,
                                )
                        else:
                            valid, msg = self._verify_decomposition(
                                lemmas,
                                target_pair,
                                goal.depth,
                                attempt * max(1, total_expected) + global_idx,
                                expected_target_statement=goal.statement,
                            )

                        if valid:
                            target_pair = (goal.statement.strip(), target_pair[1])

                        if self._trace_enabled:
                            node_id = self._trace_log_node(goal)
                            self._trace_log_candidate(
                                node_id=node_id,
                                goal=goal,
                                response_idx=global_idx,
                                attempt_num=attempt + 1,
                                raw_request=raw_request,
                                raw_response=response,
                                lemmas=lemmas,
                                target_pair=target_pair,
                                is_valid=bool(valid),
                                verify_error=None if valid else msg,
                                candidate_source=source_name,
                            )

                        if valid:
                            valid_candidates.append(
                                (lemmas, target_pair, global_idx, attempt + 1)
                            )
                            print(
                                f"    - Collected candidate #{len(valid_candidates)}"
                            )
                        else:
                            print(f"    - Verification failed: {msg[:100]}")
                            low_msg = msg.lower()
                            non_repairable = (
                                "target statement does not match" in low_msg
                                or "circular decomposition" in low_msg
                                or "hammer is disabled" in low_msg
                                or "contains 'admit" in low_msg
                                or "unsafe or malformed helper declaration" in low_msg
                                or "unsafe or malformed target declaration" in low_msg
                            )
                            if not non_repairable:
                                repair_candidates.append(
                                    {
                                        "lemmas": lemmas,
                                        "target_pair": target_pair,
                                        "error": msg,
                                        "response_idx": global_idx,
                                        "attempt_num": attempt + 1,
                                        "source": source_name,
                                    }
                                )

            except Exception as e:
                if _is_per_example_timeout(e):
                    raise
                LOGGER.error(f"LLM decomposition error: {e}")
                LOGGER.error(traceback.format_exc())

        if (
            not valid_candidates
            and repair_candidates
            and self.config.enable_refinement
        ):
            preferred_markers = (
                "already used",
                "wrong bullet",
                "cannot find witness",
                "no such contradiction",
                "unable to unify",
                "not convertible",
                "incomplete proof",
                "no such goal",
                "not found in the current environment",
                "no such hypothesis",
            )

            def repair_priority(candidate: t.Dict[str, t.Any]) -> t.Tuple[int, int]:
                error = str(candidate.get("error") or "").lower()
                preferred = any(marker in error for marker in preferred_markers)
                return (0 if preferred else 1, len(error))

            repair_candidate = min(repair_candidates, key=repair_priority)
            repair_lemmas = t.cast(
                t.List[t.Tuple[str, str]], repair_candidate["lemmas"]
            )
            repair_target = t.cast(
                t.Tuple[str, str], repair_candidate["target_pair"]
            )
            prerequisite_lemmas = [
                (stmt.strip(), "Proof. Admitted.") for stmt, _ in repair_lemmas
            ]
            repair_goal = Goal(
                statement=repair_target[0],
                proof=repair_target[1],
                depth=goal.depth,
            )
            print("    - Repairing the closest failed decomposition once...")
            refined_proof = self._try_refine_candidate_proof(
                repair_goal,
                str(repair_candidate["error"]),
                prerequisite_lemmas=prerequisite_lemmas,
            )
            if refined_proof:
                refined_target = (repair_target[0], refined_proof)
                refined_valid, refined_msg = self._verify_decomposition(
                    repair_lemmas,
                    refined_target,
                    goal.depth,
                    int(repair_candidate["attempt_num"]),
                    expected_target_statement=goal.statement,
                )
                if refined_valid:
                    refined_response_idx = 10000 + int(
                        repair_candidate["response_idx"]
                    )
                    attempt_num = int(repair_candidate["attempt_num"])
                    valid_candidates.append(
                        (
                            repair_lemmas,
                            refined_target,
                            refined_response_idx,
                            attempt_num,
                        )
                    )
                    if self._trace_enabled:
                        node_id = self._trace_log_node(goal)
                        self._trace_log_candidate(
                            node_id=node_id,
                            goal=goal,
                            response_idx=refined_response_idx,
                            attempt_num=attempt_num,
                            raw_request=None,
                            raw_response=refined_proof,
                            lemmas=repair_lemmas,
                            target_pair=refined_target,
                            is_valid=True,
                            verify_error=None,
                            candidate_source=f"{repair_candidate['source']}_refined",
                        )
                else:
                    LOGGER.warning(
                        "Refined decomposition failed final verification: %s",
                        refined_msg,
                    )

        if valid_candidates:
            LOGGER.info(f"Collected {len(valid_candidates)} valid candidate(s)")
            print(f"    - Found {len(valid_candidates)} valid candidate(s)")

            difficulty_fn = self._difficulty_from_intros_state

            if self._trace_enabled:
                try:
                    scored_all = rank_decomposition_candidates(
                        valid_candidates,
                        difficulty_fn=difficulty_fn,
                        aggregation=getattr(self.config, "ranking_aggregation", "max"),
                        ranking_strategy=getattr(
                            self.config, "ranking_strategy", "weighted"
                        ),
                        random_seed=getattr(self.config, "ranking_random_seed", 0),
                    )
                    node_id = self._make_node_id(goal)
                    for _lemmas, _target, _ridx, _aidx, _scores in scored_all:
                        self._trace_log_candidate_scores(
                            node_id=node_id,
                            response_idx=_ridx,
                            attempt_num=_aidx,
                            scores=_scores,
                        )
                except Exception as e:
                    if _is_per_example_timeout(e):
                        raise
                    LOGGER.warning(
                        f"Trace score-all failed: {type(e).__name__}: {e}"
                    )

            if len(valid_candidates) > 1:
                enable_llm_ranking = getattr(
                    self.config, "enable_llm_decomposition_ranking", True
                )
                enable_difficulty_ranking = getattr(
                    self.config, "enable_decomposition_difficulty_ranking", True
                )
                has_zero_lemma = any(len(c[0]) == 0 for c in valid_candidates)

                if enable_llm_ranking and not has_zero_lemma:
                    if self._consume_request_budget(
                        1, reason=f"llm_ranking:depth={goal.depth}"
                    ):
                        context_lemmas = self.proven_context.get_lemma_statements()[:10]
                        ranked_candidates = rank_decomposition_candidates_with_llm(
                            candidates=valid_candidates,
                            original_statement=goal.statement,
                            config=self.config,
                            usage_tracker=self.usage,
                            context_lemmas=context_lemmas,
                            difficulty_fn=difficulty_fn,
                            aggregation=getattr(
                                self.config, "ranking_aggregation", "max"
                            ),
                            ranking_strategy=getattr(
                                self.config, "ranking_strategy", "weighted"
                            ),
                            random_seed=getattr(self.config, "ranking_random_seed", 0),
                        )
                        valid_candidates = [
                            (lemmas, target, ridx, aidx)
                            for lemmas, target, ridx, aidx, _ in ranked_candidates
                        ]
                    elif enable_difficulty_ranking:
                        ranked_candidates = rank_decomposition_candidates(
                            valid_candidates,
                            difficulty_fn=difficulty_fn,
                            aggregation=getattr(
                                self.config, "ranking_aggregation", "max"
                            ),
                            ranking_strategy=getattr(
                                self.config, "ranking_strategy", "weighted"
                            ),
                            random_seed=getattr(self.config, "ranking_random_seed", 0),
                        )
                        valid_candidates = [
                            (lemmas, target, ridx, aidx)
                            for lemmas, target, ridx, aidx, _ in ranked_candidates
                        ]
                elif enable_difficulty_ranking:
                    ranked_candidates = rank_decomposition_candidates(
                        valid_candidates,
                        difficulty_fn=difficulty_fn,
                        aggregation=getattr(self.config, "ranking_aggregation", "max"),
                        ranking_strategy=getattr(
                            self.config, "ranking_strategy", "weighted"
                        ),
                        random_seed=getattr(self.config, "ranking_random_seed", 0),
                    )
                    valid_candidates = [
                        (lemmas, target, ridx, aidx)
                        for lemmas, target, ridx, aidx, _ in ranked_candidates
                    ]
                else:
                    valid_candidates = [
                        c for c in valid_candidates if len(c[0]) == 0
                    ] + [c for c in valid_candidates if len(c[0]) > 0]

            return valid_candidates, valid_candidates[0][1]

        LOGGER.warning("No valid decomposition found")
        return None

    def _parse_decomposition(
        self, response: str
    ) -> t.Tuple[t.List[t.Tuple[str, str]], t.Optional[t.Tuple[str, str]]]:
        response = re.sub(r"```coq\n?|```\n?", "", response or "")
        response = re.sub(r"\*\*|__", "", response)
        response = response.strip()

        lemma_blocks: t.List[str] = []
        target_blocks: t.List[str] = []

        tag_matches = list(re.finditer(r"\[(LEMMA|TARGET|END)\]", response))
        if tag_matches:
            cur_kind: t.Optional[str] = None
            cur_start = 0
            for m in tag_matches:
                tag = m.group(1)
                if cur_kind is not None:
                    chunk = response[cur_start : m.start()].strip()
                    if chunk:
                        if cur_kind == "LEMMA":
                            lemma_blocks.append(chunk)
                        elif cur_kind == "TARGET":
                            target_blocks.append(chunk)
                if tag in ("LEMMA", "TARGET"):
                    cur_kind = tag
                    cur_start = m.end()
                else:
                    cur_kind = None
            if cur_kind is not None:
                chunk = response[cur_start:].strip()
                if chunk:
                    if cur_kind == "LEMMA":
                        lemma_blocks.append(chunk)
                    elif cur_kind == "TARGET":
                        target_blocks.append(chunk)

        def extract_stmt_proof(block: str, *, is_target: bool) -> t.Tuple[str, str]:
            block = block.strip()
            block = re.sub(r"```coq\n?|```\n?", "", block)
            block = "\n".join(
                line.strip() for line in block.splitlines() if line.strip()
            )
            m = _PROOF_SPLIT_RE.search(block)
            if m:
                stmt = block[: m.start()].strip()
                if stmt and not stmt.endswith("."):
                    stmt += "."
                if not is_target:
                    return stmt, ""
                proof_header = m.group(0).strip()
                proof_body = block[m.end() :].strip()
                m_end = re.search(r"\b(?:Qed|Defined)\.", proof_body)
                if m_end:
                    proof_body = proof_body[: m_end.end()].strip()
                proof = f"{proof_header}\n{proof_body}"
                return stmt, proof
            if not is_target:
                stmt = block
                if stmt and not stmt.endswith("."):
                    stmt += "."
                return stmt, ""
            stmt = block
            if stmt and not stmt.endswith("."):
                stmt += "."
            return stmt, "Proof. Admitted."

        if not tag_matches and response:
            stmt, proof = extract_stmt_proof(response, is_target=True)
            if self._is_safe_single_declaration(stmt) and (
                proof.rstrip().endswith("Qed.") or proof.rstrip().endswith("Defined.")
            ):
                return [], (stmt, proof)
            return [], None

        lemmas = [extract_stmt_proof(block, is_target=False) for block in lemma_blocks]
        target_pair = (
            extract_stmt_proof(target_blocks[0], is_target=True)
            if target_blocks
            else None
        )
        return lemmas, target_pair

    def _verify_decomposition(
        self,
        lemmas: t.List[t.Tuple[str, str]],
        target_pair: t.Tuple[str, str],
        depth: int,
        attempt: int,
        expected_target_statement: t.Optional[str] = None,
    ) -> t.Tuple[bool, str]:
        target_stmt, target_proof = target_pair

        for lemma_stmt, _ in lemmas:
            if not self._is_safe_single_declaration(lemma_stmt):
                return False, "Unsafe or malformed helper declaration"
        if not self._is_safe_single_declaration(target_stmt):
            return False, "Unsafe or malformed target declaration"

        canonical_target_stmt = (
            expected_target_statement.strip()
            if expected_target_statement and expected_target_statement.strip()
            else target_stmt.strip()
        )

        circular_msg = self._check_circular_decomposition(lemmas, canonical_target_stmt)
        if circular_msg:
            return False, circular_msg

        prerequisite_lemmas = [(stmt.strip(), "Proof. Admitted.") for stmt, _ in lemmas]
        cur_goal = Goal(statement=canonical_target_stmt, depth=depth, proof=None)

        success, message, _ = self._verify_proof(
            goal=cur_goal,
            proof=target_proof,
            prerequisite_lemmas=prerequisite_lemmas,
        )
        if success:
            LOGGER.info("Decomposition verified")
            return True, "Decomposition verified successfully"
        LOGGER.error(f"Decomposition verification failed: {message}")
        return False, message

    @staticmethod
    def _same_declaration_body(expected: str, actual: str) -> bool:
        decl = re.compile(
            r"^\s*(?:Lemma|Theorem|Example|Remark|Fact|Corollary|Proposition)"
            r"\s+[A-Za-z_][A-Za-z0-9_']*\s*(.*?)\s*\.\s*$",
            flags=re.DOTALL,
        )
        expected_match = decl.match(_normalize_unicode_coq(expected or ""))
        actual_match = decl.match(_normalize_unicode_coq(actual or ""))
        if expected_match is None or actual_match is None:
            return False
        expected_body = re.sub(r"\s+", "", expected_match.group(1))
        actual_body = re.sub(r"\s+", "", actual_match.group(1))
        return expected_body == actual_body

    @staticmethod
    def _strip_coq_comments(source: str) -> str:
        out: t.List[str] = []
        depth = 0
        i = 0
        while i < len(source):
            if source.startswith("(*", i):
                depth += 1
                i += 2
            elif depth and source.startswith("*)", i):
                depth -= 1
                i += 2
            else:
                if depth == 0:
                    out.append(source[i])
                i += 1
        if depth:
            return ""
        return "".join(out)

    @classmethod
    def _is_safe_single_declaration(cls, statement: str) -> bool:
        clean = cls._strip_coq_comments(statement or "").strip()
        if not clean:
            return False

        allowed = r"(?:Lemma|Theorem|Example|Remark|Fact|Corollary|Proposition)"
        declaration = re.fullmatch(
            rf"{allowed}\s+[A-Za-z_][A-Za-z0-9_']*(?P<tail>.+)\.\s*",
            clean,
            flags=re.DOTALL,
        )
        if declaration is None:
            return False

        depth = 0
        statement_colon = False
        matching = {")": "(", "]": "[", "}": "{"}
        stack: t.List[str] = []
        for char in declaration.group("tail"):
            if char in "([{":
                stack.append(char)
                depth += 1
            elif char in ")]}":
                if not stack or stack.pop() != matching[char]:
                    return False
                depth -= 1
            elif char == ":" and depth == 0:
                statement_colon = True
                break
        if not statement_colon:
            return False

        vernacular = (
            r"Axiom|Axioms|Parameter|Parameters|Variable|Variables|Hypothesis|"
            r"Hypotheses|Conjecture|Lemma|Theorem|Example|Remark|Fact|Corollary|"
            r"Proposition|Definition|Fixpoint|CoFixpoint|Inductive|CoInductive|"
            r"Record|Class|Instance|Module|Section|End|Require|Import|Export|"
            r"Include|Notation|Infix|Ltac|Goal|Proof|Qed|Defined|Admitted|Abort"
        )
        if re.search(rf"\.\s*(?:{vernacular})\b", clean, flags=re.IGNORECASE):
            return False

        unsafe = (
            r"Axiom|Axioms|Parameter|Parameters|Variable|Variables|Hypothesis|"
            r"Hypotheses|Conjecture|Proof|Qed|Defined|Admitted|Abort"
        )
        return re.search(rf"\b(?:{unsafe})\b", clean, flags=re.IGNORECASE) is None

    def _check_circular_decomposition(
        self, lemmas: t.List[t.Tuple[str, str]], target_stmt: str
    ) -> t.Optional[str]:
        target_sig = self.extract_type_signature(target_stmt)
        target_normalized = self.normalize_type(target_sig) if target_sig else None
        target_decl_sig = normalize_declaration_signature(target_stmt)
        stack = getattr(self, "stack", None)

        for lemma_stmt, _ in lemmas:
            if stack is not None and stack.contains_equivalent_goal(lemma_stmt):
                LOGGER.warning("Potential circular decomposition detected via ancestor stack")
                return "Circular decomposition: sub-lemma repeats an active ancestor goal"
            lemma_decl_sig = normalize_declaration_signature(lemma_stmt)
            if target_decl_sig and lemma_decl_sig and lemma_decl_sig == target_decl_sig:
                LOGGER.warning("Potential circular decomposition detected")
                return "Circular decomposition: sub-lemma has same type as target"
            if target_normalized:
                lemma_sig = self.extract_type_signature(lemma_stmt)
                if lemma_sig and self.normalize_type(lemma_sig) == target_normalized:
                    LOGGER.warning("Potential circular decomposition detected")
                    return "Circular decomposition: sub-lemma has same type as target"

        return None

    @staticmethod
    def extract_type_signature(statement: str) -> t.Optional[str]:
        decl = re.match(
            r"^\s*(?:Lemma|Theorem|Example|Remark|Fact|Corollary|Proposition)"
            r"\s+[A-Za-z_][A-Za-z0-9_']*(?P<tail>.+)\.\s*$",
            _normalize_unicode_coq(statement or ""),
            flags=re.DOTALL,
        )
        if decl is None:
            return None
        tail = decl.group("tail")
        depth = 0
        for idx, ch in enumerate(tail):
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth = max(0, depth - 1)
            elif ch == ":" and depth == 0:
                return tail[idx + 1 :].strip()
        return None

    @staticmethod
    def normalize_type(type_str: str) -> str:
        return re.sub(r"\s+", "", _normalize_unicode_coq(type_str or ""))

    def _extract_lemma_name(self, statement: str) -> str:
        match = re.search(
            r"^\s*(?:Lemma|Theorem|Fact|Remark|Corollary|Proposition|Example)\s+([a-zA-Z_][a-zA-Z0-9_']*)\b",
            statement or "",
            flags=re.MULTILINE,
        )
        return match.group(1) if match else "unnamed"

    def _get_rollout_count(self, goal: Goal) -> int:
        base_rollout = self.config.rollout
        if not self.config.enable_adaptive_rollout:
            return base_rollout

        goal_key = goal.statement.strip()
        failure_count = self.goal_failure_count.get(goal_key, 0)
        adaptive_rollout = min(base_rollout * (1 + failure_count), base_rollout * 2)
        if adaptive_rollout > base_rollout:
            LOGGER.info(
                f"Adaptive rollout: {base_rollout} -> {adaptive_rollout} (failures={failure_count})"
            )
        return int(adaptive_rollout)

    def _build_complete_proof(self, main_goal_stmt: str) -> t.Optional[str]:
        collected = self._collect_proof_blocks(main_goal_stmt)
        if collected is None:
            return None

        blocks, deps_map = collected
        blocks = self._alpha_rename_blocks(blocks, deps_map, root_stmt=main_goal_stmt)

        parts: t.List[str] = []
        for stmt, proof in blocks:
            clean_stmt = (stmt or "").strip()
            if not clean_stmt.endswith("."):
                clean_stmt += "."
            parts.append(f"{clean_stmt}\n{(proof or '').strip()}")

        return "\n\n".join(parts) if parts else None

    def _collect_proof_blocks(
        self,
        main_goal_stmt: str,
    ) -> t.Optional[t.Tuple[t.List[t.Tuple[str, str]], t.Dict[str, t.List[str]]]]:
        emitted: t.Set[str] = set()
        visiting: t.Set[str] = set()
        blocks: t.List[t.Tuple[str, str]] = []
        deps_map: t.Dict[str, t.List[str]] = {}

        def dfs(stmt: str) -> bool:
            stmt_key = (stmt or "").strip()
            if not stmt_key:
                return False
            if stmt_key in emitted:
                return True
            if stmt_key in visiting:
                LOGGER.warning(
                    f"Circular dependency detected while building proof: {stmt_key[:80]}"
                )
                return False

            visiting.add(stmt_key)

            if self.proven_context.contains(stmt_key):
                got = self.proven_context.get(stmt_key)
                if got is None:
                    LOGGER.error(
                        f"Lemma marked proven but missing proof: {stmt_key[:80]}"
                    )
                    visiting.remove(stmt_key)
                    return False
                stmt0, proof0 = got
                deps_map[stmt_key] = []
                blocks.append((stmt0, proof0))
            else:
                decomp_info = self.proven_context.decompositions.get(stmt_key)
                if not decomp_info:
                    LOGGER.error(
                        f"Lemma not found in proven context or decompositions: {stmt_key[:80]}"
                    )
                    visiting.remove(stmt_key)
                    return False

                sub_lemma_stmts, target_proof = decomp_info
                deps_map[stmt_key] = [
                    (s or "").strip()
                    for s in (sub_lemma_stmts or [])
                    if (s or "").strip()
                ]
                for sub_stmt in deps_map[stmt_key]:
                    if not dfs(sub_stmt):
                        visiting.remove(stmt_key)
                        return False
                blocks.append((stmt_key, target_proof))

            visiting.remove(stmt_key)
            emitted.add(stmt_key)
            return True

        ok = dfs(main_goal_stmt)
        return (blocks, deps_map) if ok and blocks else None

    @staticmethod
    def _extract_decl_name_from_statement(statement: str) -> t.Optional[str]:
        if not statement:
            return None
        m = re.match(
            r"^\s*(?:Lemma|Theorem|Fact|Remark|Corollary|Proposition|Example)\s+([a-zA-Z_][a-zA-Z0-9_']*)\b",
            statement.strip(),
            flags=re.DOTALL,
        )
        return m.group(1) if m else None

    @staticmethod
    def _rename_decl_in_statement(statement: str, old_name: str, new_name: str) -> str:
        if not statement or not old_name or not new_name:
            return statement
        pat = (
            r"^(\s*(?:Lemma|Theorem|Fact|Remark|Corollary|Proposition|Example)\s+)"
            + re.escape(old_name)
            + r"\b"
        )
        return re.sub(pat, r"\1" + new_name, statement, count=1, flags=re.DOTALL)

    @staticmethod
    def _replace_ident_occurrences(text: str, old: str, new: str) -> str:
        if not text or not old or not new:
            return text
        pattern = r"(?<![A-Za-z0-9_'])" + re.escape(old) + r"(?![A-Za-z0-9_'])"
        return re.sub(pattern, new, text)

    def _alpha_rename_blocks(
        self,
        blocks: t.List[t.Tuple[str, str]],
        deps_map: t.Dict[str, t.List[str]],
        root_stmt: str,
    ) -> t.List[t.Tuple[str, str]]:
        if not blocks:
            return blocks

        stmt_keys_in_order = [(s or "").strip() for s, _ in blocks]
        name_to_stmt_keys: t.Dict[str, t.List[str]] = {}
        stmt_key_to_name: t.Dict[str, str] = {}
        for stmt, _proof in blocks:
            key = (stmt or "").strip()
            name = self._extract_decl_name_from_statement(stmt)
            if not name:
                continue
            stmt_key_to_name[key] = name
            name_to_stmt_keys.setdefault(name, []).append(key)

        used_names: t.Set[str] = set(self.file_lemma_names)
        used_names.update(stmt_key_to_name.values())

        rename_by_stmt_key: t.Dict[str, t.Tuple[str, str]] = {}
        for name, keys in name_to_stmt_keys.items():
            if len(keys) <= 1:
                continue
            suffix = 1
            for k in keys[1:]:
                while True:
                    candidate = f"{name}__ai4coq_{suffix}"
                    suffix += 1
                    if candidate not in used_names:
                        used_names.add(candidate)
                        rename_by_stmt_key[k] = (name, candidate)
                        break

        if not rename_by_stmt_key:
            return blocks

        reverse_adj: t.Dict[str, t.List[str]] = {}
        for parent, children in deps_map.items():
            for child in children:
                reverse_adj.setdefault(child.strip(), []).append(parent.strip())

        def ancestors_of(stmt_key: str) -> t.Set[str]:
            seen: t.Set[str] = set()
            q = [stmt_key]
            while q:
                cur = q.pop()
                for p in reverse_adj.get(cur, []):
                    if p not in seen:
                        seen.add(p)
                        q.append(p)
            return seen

        new_blocks: t.List[t.Tuple[str, str]] = list(blocks)
        orig_keys_in_order = list(stmt_keys_in_order)

        for stmt_key, (old, new) in rename_by_stmt_key.items():
            affected = ancestors_of(stmt_key)
            affected.add(stmt_key)
            for i, (stmt, proof) in enumerate(new_blocks):
                orig_k = orig_keys_in_order[i]
                if orig_k == stmt_key:
                    stmt = self._rename_decl_in_statement(stmt, old, new)
                if orig_k in affected:
                    proof = self._replace_ident_occurrences(proof or "", old, new)
                new_blocks[i] = (stmt, proof)

        return new_blocks

    def _print_proof_stack_status(self) -> None:
        if self.stack.empty():
            print("\nProof Stack: [EMPTY]")
            return

        print(f"\nProof Stack (size={len(self.stack.stack)}):")
        print("-" * 80)
        for i in range(len(self.stack.stack) - 1, -1, -1):
            goal = self.stack.stack[i]
            name = self._extract_lemma_name(goal.statement)
            position = (
                "TOP"
                if i == len(self.stack.stack) - 1
                else f"  {len(self.stack.stack) - i - 1}"
            )
            stmt_preview = goal.statement.strip().replace("\n", " ")
            print(f"  [{position}] {name} (depth={goal.depth}) - {stmt_preview}")
        print("-" * 80)

    def _snapshot_search_state(self) -> t.Dict[str, t.Any]:
        return {
            "stack": copy.deepcopy(self.stack),
            "proven_context": copy.deepcopy(self.proven_context),
        }

    def _restore_search_state(self, snapshot: t.Dict[str, t.Any]) -> None:
        self.stack = copy.deepcopy(snapshot["stack"])
        self.proven_context = copy.deepcopy(snapshot["proven_context"])

    def _trace_log_simple_candidate(
        self, goal: Goal, proof: str, source: str
    ) -> None:
        if not self._trace_enabled:
            return
        node_id = self._trace_log_node(goal)
        cid = self._trace_log_candidate(
            node_id=node_id,
            goal=goal,
            response_idx=0,
            attempt_num=0,
            raw_request=None,
            raw_response=source,
            lemmas=[],
            target_pair=(goal.statement.strip(), proof),
            is_valid=True,
            verify_error=None,
            candidate_source=source,
        )
        if goal.depth == 0:
            self._trace_root_candidate_id = cid

    def _try_only_direct_proof(self, goal: Goal) -> bool:
        print("  [only_direct_proof] Attempting direct proof only...")

        if not self.direct_proof_template:
            LOGGER.error("only_direct_proof=True but no direct_proof_template loaded")
            return False

        direct_prompt = self._build_budgeted_prompt(goal, self.direct_proof_template)
        rollout_count = self.config.rollout
        direct_temp = float(getattr(self.config, "direct_proof_temperature", 1.0))
        direct_cfg = OpenaiChatPromptConfig(
            model=self.config.model,
            n=max(1, rollout_count),
            temperature=direct_temp,
        )

        try:
            responses, llm_usage = self._chat_code_with_tool_fallback(
                direct_prompt, direct_cfg
            )
            self.usage.add_child(llm_usage)
        except Exception as e:
            if _is_per_example_timeout(e):
                raise
            LOGGER.error(f"[only_direct_proof] LLM call failed: {e}")
            return False

        if not responses:
            return False

        for idx, response in enumerate(responses, 1):
            _, target_pair = self._parse_decomposition(response)
            if not target_pair:
                continue

            target_stmt, target_proof = target_pair
            if not self._is_safe_single_declaration(target_stmt):
                continue

            ok, msg, _ = self._verify_proof(goal, target_proof)
            if ok:
                print(f"    - Response {idx}: Direct proof verified")
                self._record_verified_leaf(goal, target_proof, "direct")
                return True
            print(f"    - Response {idx}: Verification failed: {msg[:100]}")

        return False

    def _try_reuse_verified_lemma(self, goal: Goal) -> t.Optional[str]:
        sig = normalize_declaration_signature(goal.statement)
        if not sig:
            return None
        cache = getattr(self, "_verified_lemma_cache", None)
        cached_proof = cache.get(sig) if isinstance(cache, dict) else None
        if not cached_proof:
            hit = self.proven_context.get_by_signature(goal.statement)
            if hit is not None:
                cached_proof = hit[1]
        if not cached_proof:
            return None
        ok, _, _ = self._verify_proof(goal, cached_proof)
        return cached_proof if ok else None

    def _record_verified_leaf(self, goal: Goal, proof: str, source: str) -> None:
        self._trace_log_simple_candidate(goal, proof, source)
        self.proven_context.add(goal.statement.strip(), proof)
        sig = normalize_declaration_signature(goal.statement)
        cache = getattr(self, "_verified_lemma_cache", None)
        if sig and isinstance(cache, dict):
            cache[sig] = proof

    def _solve_goal_dfs(self, goal: Goal) -> bool:
        self.stack.push(goal)
        if self._trace_enabled:
            self._trace_log_node(goal)

        self._print_proof_stack_status()
        print(f"\n[Depth {goal.depth}] Processing: {goal.statement[:80]}...")
        print(f"Stack size: {len(self.stack.stack)}")

        if self._check_time_budget(reason=f"enter_goal:depth={goal.depth}"):
            self.goal_failure_count[goal.statement.strip()] = (
                self.goal_failure_count.get(goal.statement.strip(), 0) + 1
            )
            self.stack.pop()
            return False

        if self._request_budget_exhausted:
            print("  Request budget exhausted, stopping this example")
            self.stack.pop()
            return False

        if self.proven_context.contains(goal.statement.strip()):
            print("  Already proven")
            self.stack.pop()
            return True

        reused_proof = self._try_reuse_verified_lemma(goal)
        if reused_proof:
            print("  Reused verified proof from normalized-signature cache")
            self._record_verified_leaf(goal, reused_proof, "cache_reuse")
            self.stack.pop()
            return True

        if self.config.enable_hammer:
            success, proof = self._try_hammer(goal)
            if success:
                self._record_verified_leaf(goal, proof, "hammer")
                self.stack.pop()
                return True

        if getattr(self.config, "only_direct_proof", False):
            success = self._try_only_direct_proof(goal)
            self.stack.pop()
            return success

        is_leaf_node = goal.depth >= self.config.fixed_decomposition_depth
        if is_leaf_node and self.config.enable_leaf_solver:
            print("  Reached leaf node depth, using leaf solver...")
            self.project_context = self._build_dynamic_project_context(
                goal.statement, token_budget=1400
            )
            success, proof_or_error = self.leaf_solver.solve(goal)
            if success:
                print("  Leaf solver succeeded")
                self._record_verified_leaf(goal, proof_or_error, "leaf_solver")
                self.stack.pop()
                return True
            print(f"  Leaf solver failed: {proof_or_error[:100]}")
            if goal.depth >= self.config.max_recursion_depth:
                LOGGER.error("Max recursion depth reached after leaf solver failure")
            self.stack.pop()
            return False

        if not is_leaf_node and goal.depth >= self.config.max_recursion_depth:
            print(f"  Max recursion depth reached ({self.config.max_recursion_depth})")
            LOGGER.error("Max recursion depth reached")
            self.stack.pop()
            return False

        result = self._llm_decompose(goal)
        if not result:
            print("  - All decomposition attempts failed")
            self.goal_failure_count[goal.statement.strip()] = (
                self.goal_failure_count.get(goal.statement.strip(), 0) + 1
            )
            self.stack.pop()
            return False

        valid_candidates, _ = result
        top_b = max(1, int(getattr(self.config, "online_top_b", 1)))
        if len(valid_candidates) > top_b:
            print(
                f"    - Truncate candidates to topB={top_b} (from {len(valid_candidates)})"
            )
        valid_candidates = valid_candidates[:top_b]
        self.candidate_decompositions.setdefault(goal.depth, {})[
            goal.statement.strip()
        ] = list(valid_candidates)

        if self._check_time_budget(
            reason=f"before_candidate_loop:depth={goal.depth}"
        ):
            self.goal_failure_count[goal.statement.strip()] = (
                self.goal_failure_count.get(goal.statement.strip(), 0) + 1
            )
            self.stack.pop()
            return False

        base_snapshot = self._snapshot_search_state()
        any_success = False
        success_snapshot: t.Optional[t.Dict[str, t.Any]] = None
        try_all = bool(getattr(self.config, "online_try_all_topb", False))

        for cand_idx, (lemmas, target_pair, response_idx, attempt_num) in enumerate(
            valid_candidates, 1
        ):
            if self._check_time_budget(
                reason=f"candidate_loop:depth={goal.depth}:cand={cand_idx}"
            ):
                self.goal_failure_count[goal.statement.strip()] = (
                    self.goal_failure_count.get(goal.statement.strip(), 0) + 1
                )
                self.stack.pop()
                return False

            if cand_idx > 1:
                self._restore_search_state(base_snapshot)
                goal = self.stack.peek()

            _target_stmt, target_proof = target_pair
            print(
                f"    - Trying candidate #{cand_idx} (response {response_idx}, attempt {attempt_num})"
            )

            goal.proof = target_proof
            sub_lemma_stmts = [stmt.strip() for stmt, _ in lemmas]
            goal.decomposed = True
            goal.sub_lemmas = sub_lemma_stmts

            all_ok = True
            for stmt, proof in lemmas:
                if self._check_time_budget(
                    reason=f"before_child:depth={goal.depth}:cand={cand_idx}"
                ):
                    all_ok = False
                    break
                child_goal = Goal(
                    statement=stmt.strip(), proof=proof, depth=goal.depth + 1
                )
                if not self._solve_goal_dfs(child_goal):
                    all_ok = False
                    break

            if self._trace_enabled:
                self._trace_log_candidate_outcome(
                    node_id=self._make_node_id(goal),
                    response_idx=response_idx,
                    attempt_num=attempt_num,
                    cand_idx=cand_idx,
                    success=bool(all_ok),
                    try_all_topb=try_all,
                    note="dfs_all_children_solved" if all_ok else "dfs_child_failed",
                )

            if all_ok:
                if goal.depth == 0 and self._trace_enabled:
                    self._trace_root_candidate_id = self._make_candidate_id(
                        self._make_node_id(goal), response_idx, attempt_num
                    )
                if not sub_lemma_stmts:
                    sig = normalize_declaration_signature(goal.statement)
                    if sig:
                        self._verified_lemma_cache[sig] = target_proof
                self.proven_context.add_decomposition(
                    goal.statement.strip(),
                    sub_lemma_stmts,
                    target_proof,
                )
                self.stack.pop()
                any_success = True
                if try_all:
                    success_snapshot = self._snapshot_search_state()
                    if cand_idx < len(valid_candidates):
                        self._restore_search_state(base_snapshot)
                        goal = self.stack.peek()
                    continue
                return True

        if any_success:
            if success_snapshot is not None:
                self._restore_search_state(success_snapshot)
            return True

        print("  - All topB candidates failed in DFS")
        self.goal_failure_count[goal.statement.strip()] = (
            self.goal_failure_count.get(goal.statement.strip(), 0) + 1
        )
        self.stack.pop()
        return False

    def run(self) -> t.Tuple[bool, t.Optional[Environment]]:
        LOGGER.info(f"Starting recursive decompose for: {self.example.name}")

        try:
            if self._check_time_budget(reason="runner_start"):
                return False, None

            main_goal = Goal(statement=self.example.proposition_command.strip(), depth=0)
            success = self._solve_goal_dfs(main_goal)
            if not success:
                return False, None

            print(f"\n{'=' * 80}")
            print("All goals proven")
            print(f"{'=' * 80}\n")

            final_proof = self._build_complete_proof(main_goal.statement)
            if final_proof is None:
                LOGGER.error("Failed to build complete proof")
                return False, None

            print(f"Complete proof built ({len(final_proof)} chars)")

            temp_env = None
            try:
                _, temp_env = self.make_agent_and_environment(
                    self.example.proposition_command,
                    self.example.hint,
                    self.example.location,
                    None,
                )
                print("Verifying complete proof...")
                result = temp_env.run_code(final_proof)

                if isinstance(result, CoqError):
                    LOGGER.error(f"Final proof verification failed: {result.message}")
                    print(f"Verification failed: {result.message}")
                    if self._trace_enabled:
                        self._trace_write_jsonl(
                            self._trace_candidates_path,
                            {
                                "record_type": "final_verify",
                                "run_id": self._trace_run_id,
                                "example_name": self.example.name,
                                "root_candidate_id": getattr(
                                    self, "_trace_root_candidate_id", None
                                ),
                                "verified": False,
                                "error": str(result.message),
                            },
                        )
                    try:
                        temp_env.leaf_solved = True
                        temp_env.unverified_complete_proof = final_proof
                        temp_env.final_verify_error = str(result.message)
                    except Exception:
                        pass
                    if temp_env is not None:
                        try:
                            temp_env.teardown()
                        except Exception as e:
                            LOGGER.warning(f"Failed to teardown temp_env: {e}")
                    return False, temp_env

                LOGGER.info("Final proof verified")
                print("Final proof verification succeeded")
                if self._trace_enabled:
                    self._trace_write_jsonl(
                        self._trace_candidates_path,
                        {
                            "record_type": "final_verify",
                            "run_id": self._trace_run_id,
                            "example_name": self.example.name,
                            "root_candidate_id": getattr(
                                self, "_trace_root_candidate_id", None
                            ),
                            "verified": True,
                            "error": None,
                        },
                    )
                temp_env.complete_proof = final_proof
                try:
                    temp_env.leaf_solved = True
                except Exception:
                    pass
                return True, temp_env

            except Exception as e:
                if _is_per_example_timeout(e):
                    if temp_env is not None:
                        try:
                            temp_env.teardown()
                        except Exception:
                            pass
                    raise
                LOGGER.error(f"Failed to create final environment: {e}")
                LOGGER.error(traceback.format_exc())
                if temp_env is not None:
                    try:
                        temp_env.teardown()
                    except Exception as teardown_err:
                        LOGGER.warning(f"Failed to teardown temp_env: {teardown_err}")
                return False, None

        finally:
            self._teardown_verifier_coq()
