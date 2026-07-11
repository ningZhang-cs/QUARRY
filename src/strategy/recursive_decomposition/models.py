import re
import typing as t
from dataclasses import dataclass, field


_UNICODE_TO_ASCII = {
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


def _strip_nested_coq_comments(source: str) -> str:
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
    return "".join(out) if depth == 0 else source


def normalize_declaration_signature(statement: str) -> t.Optional[str]:
    clean = _strip_nested_coq_comments(statement or "").strip()
    for k, v in _UNICODE_TO_ASCII.items():
        clean = clean.replace(k, v)
    match = re.match(
        r"^\s*(?:(?:Local|Global|Program|Polymorphic)\s+)*"
        r"(?:Theorem|Lemma|Corollary|Proposition|Fact|Remark|Example)\s+"
        r"[a-zA-Z_][a-zA-Z0-9_']*\s*(.+)\.\s*$",
        clean,
        flags=re.DOTALL,
    )
    if not match:
        return None
    return "".join(match.group(1).split())


@dataclass
class Goal:
    statement: str
    proof: t.Optional[str] = None
    depth: int = 0
    decomposed: bool = False
    sub_lemmas: t.List[str] = field(default_factory=list)

    def __hash__(self):
        return hash(self.statement.strip())

    def __eq__(self, other):
        if not isinstance(other, Goal):
            return False
        return self.statement.strip() == other.statement.strip()


@dataclass
class ProofStack:
    stack: t.List[Goal] = field(default_factory=list)
    history: t.Set[str] = field(default_factory=set)
    active_signatures: t.Set[str] = field(default_factory=set)

    def push(self, goal: Goal):
        self.stack.append(goal)
        self.history.add(goal.statement.strip())
        sig = self._normalize_signature(goal.statement)
        if sig:
            self.active_signatures.add(sig)

    def pop(self) -> t.Optional[Goal]:
        if not self.stack:
            return None
        goal = self.stack.pop()
        sig = self._normalize_signature(goal.statement)
        if sig:
            self.active_signatures.discard(sig)
        return goal

    def peek(self) -> t.Optional[Goal]:
        return self.stack[-1] if self.stack else None

    def empty(self) -> bool:
        return len(self.stack) == 0

    def _normalize_signature(self, statement: str) -> t.Optional[str]:
        return normalize_declaration_signature(statement)

    def contains_equivalent_goal(self, statement: str) -> bool:
        sig = self._normalize_signature(statement)
        return sig in self.active_signatures if sig else False

    def get_ancestor_goals(self, max_count: int = 10) -> t.List[str]:
        if not self.stack:
            return []

        ancestors = []
        for goal in reversed(self.stack[:-1]):
            stmt = goal.statement.strip()
            match = re.search(
                r"^\s*(?:Lemma|Theorem|Corollary|Proposition|Fact|Remark|Example)\s+([a-zA-Z_][a-zA-Z0-9_']*)",
                stmt,
            )
            if match:
                name = match.group(1)
                if len(stmt) > 150:
                    ancestors.append(f"{name} : {stmt[stmt.find(':')+1:150].strip()}...")
                else:
                    ancestors.append(stmt)
            else:
                ancestors.append(stmt[:150] + "..." if len(stmt) > 150 else stmt)

            if len(ancestors) >= max_count:
                break

        return ancestors


@dataclass
class ProvenContext:
    lemmas: t.List[t.Tuple[str, str]] = field(default_factory=list)
    proven_goals: t.Set[str] = field(default_factory=set)
    proven_signatures: t.Dict[str, t.Tuple[str, str]] = field(default_factory=dict)
    decompositions: t.Dict[str, t.Tuple[t.List[str], str]] = field(default_factory=dict)

    def add(self, statement: str, proof: str):
        key = statement.strip()
        if key not in self.proven_goals:
            self.lemmas.append((statement, proof))
            self.proven_goals.add(key)
        sig = normalize_declaration_signature(statement)
        if sig and sig not in self.proven_signatures:
            self.proven_signatures[sig] = (statement, proof)

    def add_decomposition(self, statement: str, sub_lemmas: t.List[str], target_proof: str):
        self.decompositions[statement.strip()] = (sub_lemmas, target_proof)

    def contains(self, statement: str) -> bool:
        return statement.strip() in self.proven_goals

    def get(self, statement: str) -> t.Optional[t.Tuple[str, str]]:
        for stmt, proof in self.lemmas:
            if stmt.strip() == statement.strip():
                return (stmt, proof)
        return None

    def get_by_signature(self, statement: str) -> t.Optional[t.Tuple[str, str]]:
        sig = normalize_declaration_signature(statement)
        if not sig:
            return None
        return self.proven_signatures.get(sig)

    def get_context_script(self) -> str:
        return "\n\n".join([f"{stmt}\n{proof}" for stmt, proof in self.lemmas])

    def get_lemma_statements(self) -> t.List[str]:
        return [stmt for stmt, _ in self.lemmas]


@dataclass
class RecursiveDecomposeConfig:
    max_recursion_depth: int = 5
    max_decomposition_attempts: int = 1
    rollout: int = 8
    max_requests_per_example: t.Optional[int] = None
    max_minutes_per_example: t.Optional[float] = None
    enable_hammer: bool = False
    enable_sauto: bool = False
    enable_refinement: bool = False
    max_refinement_attempts: int = 0
    hammer_timeout: int = 30
    model: str = "deepseek-v3-2-251201"
    temperature: float = 1.0
    use_direct_proof_prompt: bool = True
    direct_proof_prompt_file: str = "direct_proof.txt"
    only_direct_proof: bool = False
    direct_proof_temperature: float = 1.0
    direct_proof_rollout: t.Optional[int] = 1
    decompose_prompt_max_tokens: int = 2400
    proven_context_max_tokens: int = 600
    online_top_b: int = 1
    online_try_all_topb: bool = False
    enable_adaptive_rollout: bool = False
    enable_leaf_solver: bool = False
    fixed_decomposition_depth: int = 6
    leaf_solver_type: str = "cobblestone"
    leaf_proof_strategy: str = "tactic"
    leaf_max_iterations: int = 5
    leaf_max_holes_per_iteration: int = 10
    leaf_llm_temperature: float = 1.0
    leaf_llm_n_samples: int = 1
    leaf_beam_size: int = 5
    leaf_n_responses: int = 3
    leaf_max_tactic_steps: int = 20
    leaf_enable_llm_sorting: bool = True
    enable_llm_decomposition_ranking: bool = True
    enable_decomposition_difficulty_ranking: bool = True
    ranking_strategy: str = "weighted"
    ranking_aggregation: str = "max"
    ranking_random_seed: int = 0
    trace_enabled: bool = False
    trace_dir: t.Optional[str] = None
    trace_run_id: t.Optional[str] = None
    trace_write_intros_state: bool = False
    llm_min_score_threshold: float = 5.0
    llm_ranking_model: str = "deepseek-v3-2-251201"
    llm_ranking_temperature: float = 0.3
    llm_ranking_max_tokens: int = 2000
    max_fallback_candidates: int = 3
    difficulty_model_path: t.Optional[str] = None
