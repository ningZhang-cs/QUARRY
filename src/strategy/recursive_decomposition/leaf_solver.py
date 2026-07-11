from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from collections import deque
import logging
import re
import typing as t
from src.coq_serapy_util import parse_identifiers_in_definition, CoqError, Coq

LOGGER = logging.getLogger(__name__)

if t.TYPE_CHECKING:
    from .models import Goal
    from .runner import RecursiveDecomposeRunner


class LeafSolver(ABC):


    def __init__(self, runner: "RecursiveDecomposeRunner"):
        self.runner = runner
        self.config = runner.config

    @abstractmethod
    def solve(self, goal: "Goal") -> t.Tuple[bool, str]:

        pass


@dataclass
class ProofState:

    proof_tactics: t.List[str] = field(default_factory=list)
    goals_text: str = ""

    def __repr__(self) -> str:
        return f"ProofState(tactics={len(self.proof_tactics)}, goals={self.goals_text[:50]}...)"


@dataclass
class Template:

    state: ProofState
    proof: t.List[t.Union[str, "Template"]] = field(default_factory=list)

    def __repr__(self) -> str:
        if not self.proof:
            return '"admit."'
        return "[" + ", ".join(
            step if isinstance(step, str) else step.__repr__()
            for step in self.proof
        ) + "]"

    @property
    def tactics(self) -> t.List[str]:

        res = []
        for step in self.proof:
            if isinstance(step, str):
                res.append(step)
            else:
                if step.proof:
                    res.extend(step.tactics)
                else:
                    res.append("admit.")
        return res


class CobblestoneLeafSolver(LeafSolver):


    def solve(self, goal: "Goal") -> t.Tuple[bool, str]:

        strategy = self.config.leaf_proof_strategy

        if strategy == "template":
            return self._solve_template(goal)
        elif strategy == "tactic":
            return self._solve_tactic(goal)
        else:
            raise ValueError(f"Unknown leaf proof strategy: {strategy}")


    def _solve_template(self, goal: "Goal") -> t.Tuple[bool, str]:

        max_iterations = self.config.leaf_max_iterations

        if max_iterations == 1:

            return self._solve_single_shot(goal)
        else:

            return self._solve_template_iterative(goal)


    def _solve_single_shot(self, goal: "Goal") -> t.Tuple[bool, str]:

        LOGGER.info("🍃 Using single-shot leaf solver...")


        proof = self._generate_proof_for_goal(goal)
        if not proof or proof.strip() == "admit.":
            return False, "LLM failed to generate valid proof"


        success, message, _ = self.runner._verify_proof(goal, proof)

        if success:
            LOGGER.info(f"✅ Single-shot proof succeeded")
            return True, proof
        else:
            LOGGER.error(f"❌ Single-shot proof failed: {message[:100]}")
            return False, message


    def _solve_template_iterative(self, goal: "Goal") -> t.Tuple[bool, str]:

        max_iterations = self.config.leaf_max_iterations
        max_holes = self.config.leaf_max_holes_per_iteration

        LOGGER.info(f"🍃 Using Template leaf solver (max iterations: {max_iterations})...")


        initial_state = ProofState(
            proof_tactics=[],
            goals_text=self._format_goal(goal)
        )
        root_template = Template(state=initial_state, proof=[])
        holes_queue: t.Deque[Template] = deque([root_template])


        for iteration in range(1, max_iterations + 1):
            if not holes_queue:
                LOGGER.info(f"✅ All holes filled after {iteration-1} iterations")
                break

            LOGGER.info(f"  - Template iteration {iteration}: {len(holes_queue)} hole(s) to fill...")


            if len(holes_queue) > max_holes:
                LOGGER.warning(f"⚠️ Too many holes ({len(holes_queue)} > {max_holes}), aborting")
                return False, f"Hole explosion: {len(holes_queue)} holes generated"


            current_hole = holes_queue.popleft()


            llm_proof = self._generate_proof_for_hole(goal, current_hole)

            if not llm_proof or llm_proof.strip() == "admit.":
                LOGGER.warning(f"LLM generated admit for hole, skipping")
                current_hole.proof = []
                holes_queue.append(current_hole)
                continue


            try:
                sub_template, sub_holes = self._templatize(goal, current_hole.state, llm_proof)


                if sub_template.tactics == ["{", "admit.", "}"]:
                    LOGGER.debug("Nested admit detected, keeping hole empty")
                    current_hole.proof = []
                    holes_queue.append(current_hole)
                else:

                    current_hole.proof = sub_template.proof

                    holes_queue.extend(sub_holes)

            except Exception as e:
                LOGGER.error(f"Templatize failed: {e}")

                current_hole.proof = []
                holes_queue.append(current_hole)


        if holes_queue:
            LOGGER.warning(f"❌ {len(holes_queue)} holes remaining after {max_iterations} iterations")
            return False, f"Incomplete proof: {len(holes_queue)} unfilled holes"


        final_proof = self._build_final_proof(root_template)


        success, message, _ = self.runner._verify_proof(goal, final_proof)

        if success:
            LOGGER.info(f"✅ Template proof succeeded")
            return True, final_proof
        else:
            LOGGER.error(f"❌ Template proof verification failed: {message[:100]}")
            return False, message


    def _templatize(
        self,
        goal: "Goal",
        state: ProofState,
        llm_proof: str
    ) -> t.Tuple[Template, t.List[Template]]:


        tactics = self._split_tactics(llm_proof)


        temp_coq = Coq(
            lemma_location=self.runner.example.location,
            proposition_command=None
        )

        template = Template(state=state, proof=[])
        holes: t.List[Template] = []

        try:

            goal_stmt = goal.statement.strip()
            if not goal_stmt.endswith('.'):
                goal_stmt += '.'

            temp_coq.run_command(goal_stmt)
            temp_coq.run_command("Proof.")


            current_tactics = state.proof_tactics.copy()
            for tactic in current_tactics:
                try:
                    temp_coq.run_command(tactic, timeout_seconds=10)
                except Exception as e:
                    LOGGER.error(f"Failed to replay state tactic: {tactic[:50]}... Error: {e}")

                    h = Template(state=state, proof=[])
                    return Template(state=state, proof=[h]), [h]


            def fix_tactics(
                executed_tactics: t.List[str],
                remaining_tactics: t.List[str],
                opened_braces: int,
                drop_next: bool
            ) -> t.Tuple[Template, t.List[Template]]:


                if not remaining_tactics:

                    if temp_coq.proof_context and temp_coq.proof_context.all_goals:

                        LOGGER.warning("Incomplete proof: goals remaining but no tactics left")

                        new_state = ProofState(
                            proof_tactics=executed_tactics.copy(),
                            goals_text=self._format_coq_goals(temp_coq.proof_context.all_goals)
                        )
                        h = Template(state=new_state, proof=[])
                        template.proof.append(h)
                        holes.append(h)
                    return template, holes

                tac = remaining_tactics[0]
                rest_tactics = remaining_tactics[1:]


                if tac in ["Abort.", "Admitted."]:
                    tac = "admit."

                try:

                    temp_coq.run_command(tac, timeout_seconds=10)


                    if tac in ["admit.", "give_up."]:

                        new_state = ProofState(
                            proof_tactics=executed_tactics + [tac],
                            goals_text=self._format_current_goals(temp_coq)
                        )
                        h = Template(state=new_state, proof=[])
                        template.proof.append(h)
                        holes.append(h)
                    elif tac == "{":
                        opened_braces += 1
                        template.proof.append(tac)
                    elif tac == "}":
                        if opened_braces == 0:

                            raise Exception("Unmatched closing brace")
                        opened_braces -= 1
                        template.proof.append(tac)
                    else:

                        template.proof.append(tac)


                    return fix_tactics(
                        executed_tactics + [tac],
                        rest_tactics,
                        opened_braces,
                        False
                    )

                except Exception as err:
                    error_msg = str(err)


                    if drop_next:
                        return fix_tactics(executed_tactics, rest_tactics, opened_braces, True)


                    if m := re.match(
                        r".*Wrong bullet.*Expecting (?P<bullet>[\+\-\*]+)",
                        error_msg
                    ):
                        correct_bullet = m.group("bullet")
                        LOGGER.debug(f"Bullet error, inserting {correct_bullet}")
                        return fix_tactics(
                            executed_tactics,
                            [correct_bullet] + remaining_tactics,
                            opened_braces,
                            False
                        )


                    if m := re.match(
                        r".*No such goal.*bullet (?P<bullet>[\+\-\*]+)",
                        error_msg
                    ):
                        correct_bullet = m.group("bullet")
                        LOGGER.debug(f"Focus error, inserting {correct_bullet}")
                        return fix_tactics(
                            executed_tactics,
                            [correct_bullet] + remaining_tactics,
                            opened_braces,
                            False
                        )


                    if re.search(r"Current bullet.*not finished", error_msg):
                        LOGGER.debug("Current bullet not finished, inserting admit")
                        return fix_tactics(
                            executed_tactics,
                            ["admit."] + remaining_tactics,
                            opened_braces,
                            False
                        )


                    if re.search(r"cannot be unfocused", error_msg):
                        LOGGER.debug("Cannot unfocus, inserting admit")
                        return fix_tactics(
                            executed_tactics,
                            ["admit."] + remaining_tactics,
                            opened_braces,
                            False
                        )


                    if re.search(r"No more goals", error_msg):
                        LOGGER.debug("No more goals, dropping tactic")
                        return fix_tactics(
                            executed_tactics,
                            rest_tactics,
                            opened_braces,
                            True
                        )


                    LOGGER.debug(f"General error, inserting admit. Error: {error_msg[:100]}")
                    return fix_tactics(
                        executed_tactics,
                        ["admit."] + rest_tactics,
                        opened_braces,
                        True
                    )


            return fix_tactics(current_tactics, tactics, 0, False)

        except RecursionError:

            LOGGER.warning("RecursionError in templatize, returning single hole")
            h = Template(state=state, proof=[])
            return Template(state=state, proof=[h]), [h]

        except Exception as e:
            LOGGER.error(f"Templatize error: {e}")
            import traceback
            LOGGER.error(traceback.format_exc())

            h = Template(state=state, proof=[])
            return Template(state=state, proof=[h]), [h]

        finally:
            temp_coq.teardown()


    def _generate_proof_for_goal(self, goal: "Goal") -> str:

        prompt = self._build_goal_prompt(goal)
        return self._call_llm_and_parse(prompt)

    def _generate_proof_for_hole(self, goal: "Goal", hole_template: Template) -> str:

        prompt = self._build_hole_prompt(goal, hole_template)
        return self._call_llm_and_parse(prompt)

    def _call_llm_and_parse(self, prompt: str) -> str:

        from src.llm import chat
        from src.llm.types import OpenaiChatPromptConfig, UserMessage

        messages = [UserMessage(content=prompt)]

        rollout_config = OpenaiChatPromptConfig(
            model=self.config.model,
            n=self.config.leaf_llm_n_samples,
            temperature=self.config.leaf_llm_temperature,
            max_tokens=2000,
        )

        try:
            assistant_msgs, llm_usage = chat(messages, rollout_config)

            response = assistant_msgs[0].content if assistant_msgs else ""
            proof = self._extract_proof_from_response(response)


            if hasattr(self.runner, 'usage'):
                self.runner.usage.add_child(llm_usage)

            return proof
        except Exception as e:
            LOGGER.error(f"LLM call failed: {e}")
            import traceback
            LOGGER.error(traceback.format_exc())
            return "admit."

    def _build_goal_prompt(self, goal: "Goal") -> str:

        project_context = self.runner.project_context
        proven_context = self.runner.proven_context.get_context_script()

        decorated_context = f"""Here are some useful definitions and lemmas:

{project_context}

{proven_context}
"""

        prompt = f"""{decorated_context}

Prove the following theorem:

```coq
{goal.statement}
```

Provide a COMPLETE proof using standard Coq tactics.

**Output Format:**
```coq
Proof.
  (* Your proof tactics here *)
Qed.
```

Think step by step and provide a valid proof."""

        return prompt

    def _build_hole_prompt(self, goal: "Goal", hole_template: Template) -> str:

        project_context = self.runner.project_context
        proven_context = self.runner.proven_context.get_context_script()

        decorated_context = f"""Here are some useful definitions and lemmas:

{project_context}

{proven_context}
"""


        goal_text = hole_template.state.goals_text

        prompt = f"""{decorated_context}

You are in the middle of proving theorem: {goal.statement}

Current goal to prove:
<goal>
{goal_text}
</goal>

Provide a COMPLETE proof for this goal. Use standard Coq tactics and the provided context.

**Output Format:**
```coq
(* Your proof tactics here *)
```

Take a deep breath and walk me through the proof."""

        return prompt


    def _extract_proof_from_response(self, response: str) -> str:

        if not response:
            return "admit."


        tag_pattern = r"<proof>(.*?)</proof>"
        if match := re.search(tag_pattern, response, re.DOTALL):
            return match.group(1).strip()


        md_pattern = r"```(?:coq)?(.*?)```"
        if match := re.search(md_pattern, response, re.DOTALL):
            proof = match.group(1).strip()

            proof = re.sub(r'^\s*Proof\.\s*', '', proof)
            proof = re.sub(r'\s*Qed\.\s*$', '', proof)
            proof = re.sub(r'\s*Defined\.\s*$', '', proof)
            return proof.strip()


        return response.strip()

    def _split_tactics(self, proof: str) -> t.List[str]:


        proof = self._remove_comments(proof)


        proof = re.sub(r'^\s*Proof\.\s*', '', proof)
        proof = re.sub(r'\s*Qed\.\s*$', '', proof)
        proof = re.sub(r'\s*Defined\.\s*$', '', proof)


        tactics = []
        current = ""
        in_string = False

        i = 0
        while i < len(proof):
            char = proof[i]


            if char == '"':
                in_string = not in_string
                current += char
                i += 1
                continue

            if not in_string:

                if char in ['-', '+', '*', '{', '}']:

                    if current.strip():
                        tactics.append(current.strip())
                        current = ""


                    if char in ['-', '+', '*']:
                        bullet = char
                        j = i + 1
                        while j < len(proof) and proof[j] == char:
                            bullet += char
                            j += 1
                        tactics.append(bullet)
                        i = j
                    else:
                        tactics.append(char)
                        i += 1
                    continue


                if char == '.':
                    current += char

                    if i + 1 < len(proof) and proof[i + 1] in [' ', '\n', '\t', '\r']:
                        tactic = current.strip()
                        if tactic and tactic != '.':
                            tactics.append(tactic)
                        current = ""
                    i += 1
                    continue

            current += char
            i += 1


        if current.strip():
            tactics.append(current.strip())

        return [t for t in tactics if t and t not in ['.', '']]

    def _remove_comments(self, code: str) -> str:

        result = []
        i = 0
        while i < len(code):
            if i + 1 < len(code) and code[i:i+2] == '(*':

                depth = 1
                i += 2
                while i + 1 < len(code) and depth > 0:
                    if code[i:i+2] == '(*':
                        depth += 1
                        i += 2
                    elif code[i:i+2] == '*)':
                        depth -= 1
                        i += 2
                    else:
                        i += 1
            else:
                result.append(code[i])
                i += 1
        return ''.join(result)

    def _format_goal(self, goal: "Goal") -> str:

        return f"Goal: {goal.statement}"

    def _format_current_goals(self, coq: "Coq") -> str:

        if not coq.proof_context or not coq.proof_context.all_goals:
            return "No goals remaining"

        return self._format_coq_goals(coq.proof_context.all_goals)

    def _format_coq_goals(self, goals: t.List) -> str:

        if not goals:
            return "No goals"

        formatted = []
        for i, goal in enumerate(goals[:3], 1):

            hyps = "\n".join(goal.hypotheses) if hasattr(goal, 'hypotheses') else ""
            goal_ty = goal.goal if hasattr(goal, 'goal') else str(goal)
            formatted.append(f"Goal {i}:\n{hyps}\n{'='*40}\n{goal_ty}")

        if len(goals) > 3:
            formatted.append(f"... and {len(goals) - 3} more goals")

        return "\n\n".join(formatted)

    def _build_final_proof(self, root_template: Template) -> str:

        tactics = root_template.tactics
        proof_body = "\n  ".join(tactics)
        return f"Proof.\n  {proof_body}\nQed."


    def _solve_tactic(self, goal: "Goal") -> t.Tuple[bool, str]:

        LOGGER.info(f"🍃 Using Tactic (Beam Search) leaf solver...")

        success, proof = self._beam_search(goal)

        if success:
            LOGGER.info("✅ Beam search succeeded")
            return True, proof
        else:
            LOGGER.error(f"❌ Beam search failed: {proof}")
            return False, proof

    @dataclass
    class TacticState:

        proof_tactics: t.List[str] = field(default_factory=list)
        coq_instance: t.Optional[Coq] = None
        goals_remaining: int = 0
        previous_unsuccessful: t.List[str] = field(default_factory=list)

        def copy(self) -> "CobblestoneLeafSolver.TacticState":

            new_state = CobblestoneLeafSolver.TacticState(
                proof_tactics=self.proof_tactics.copy(),
                coq_instance=None,
                goals_remaining=self.goals_remaining,
                previous_unsuccessful=self.previous_unsuccessful.copy()
            )
            return new_state

    def _beam_search(self, goal: "Goal") -> t.Tuple[bool, str]:

        max_steps = self.config.leaf_max_tactic_steps
        beam_size = self.config.leaf_beam_size
        n_responses = self.config.leaf_n_responses


        initial_state = self._create_initial_tactic_state(goal)
        if not initial_state:
            return False, "Failed to initialize Coq instance"

        beam = [initial_state]


        for step in range(max_steps):
            LOGGER.info(f"  - Beam search step {step+1}/{max_steps}, beam size={len(beam)}")


            new_beam = self._expand_beam(beam, goal, n_responses)

            if not new_beam:
                LOGGER.warning(f"  ❌ Beam is empty at step {step}")
                best_proof = " ".join(beam[0].proof_tactics) if beam else ""
                return False, f"Beam search failed (empty beam at step {step})"


            for state in new_beam:
                if state.goals_remaining == 0:

                    proof = self._build_tactic_proof(state.proof_tactics)
                    success, msg, _ = self.runner._verify_proof(goal, proof)
                    if success:
                        LOGGER.info(f"  ✅ Found complete proof at step {step}")
                        return True, proof
                    else:
                        LOGGER.warning(f"  ⚠️ Proof looks complete but verification failed: {msg[:100]}")


            if len(new_beam) <= beam_size:
                beam = new_beam
            else:
                beam = self._prune_beam(new_beam, beam_size, goal)

            LOGGER.info(f"  - Pruned beam size: {len(beam)}")


        best_proof = " ".join(beam[0].proof_tactics) if beam else ""
        return False, f"Max steps ({max_steps}) reached, best proof: {best_proof[:100]}"

    def _create_initial_tactic_state(self, goal: "Goal") -> t.Optional["TacticState"]:

        try:
            temp_coq = Coq(
                lemma_location=self.runner.example.location,
                proposition_command=None
            )


            context_script = self.runner.proven_context.get_context_script()
            if context_script:
                context_with_admitted = re.sub(
                    r'Proof\..*?Qed\.',
                    'Proof. Admitted.',
                    context_script,
                    flags=re.DOTALL
                )
                temp_coq.run_code(context_with_admitted)


            temp_coq.run_command(goal.statement)


            if temp_coq.proof_context and temp_coq.proof_context.all_goals:
                n_goals = len(temp_coq.proof_context.all_goals)
            else:
                n_goals = 1

            return self.TacticState(
                proof_tactics=[],
                coq_instance=temp_coq,
                goals_remaining=n_goals,
                previous_unsuccessful=[]
            )
        except Exception as e:
            LOGGER.error(f"Failed to create initial state: {e}")
            return None

    def _expand_beam(
        self,
        beam: t.List["TacticState"],
        goal: "Goal",
        n_responses: int
    ) -> t.List["TacticState"]:

        new_beam = []

        for state in beam:

            candidates = self._generate_tactic_candidates(state, goal, n_responses)

            for tactic in candidates:

                if 'admit.' in tactic.lower() or 'admit ' in tactic.lower():
                    continue
                new_state = self._try_execute_tactic(state, tactic, goal)
                if new_state:
                    new_beam.append(new_state)

        return new_beam

    def _generate_tactic_candidates(
        self,
        state: "TacticState",
        goal: "Goal",
        n_responses: int
    ) -> t.List[str]:


        prompt = self._build_tactic_prompt(state, goal)


        from src.llm import chat
        from src.llm.types import OpenaiChatPromptConfig, UserMessage

        try:
            messages = [UserMessage(content=prompt)]


            rollout_config = OpenaiChatPromptConfig(
                model=self.config.model,
                n=n_responses,
                temperature=self.config.leaf_llm_temperature,
                max_tokens=1024,
            )

            req_cost = int(getattr(rollout_config, "n", 1) or 1)
            if not self.runner._consume_request_budget(req_cost, reason="leaf_solver:tactic_generate"):
                return []


            assistant_msgs, usage = chat(messages, rollout_config)
            self.runner.usage.add_child(usage)


            candidates = []
            for msg in assistant_msgs:
                tactic = self._parse_tactic_response(msg.content)
                if tactic and tactic not in candidates:
                    candidates.append(tactic)

            LOGGER.debug(f"  - Generated {len(candidates)} tactic candidates")
            return candidates

        except Exception as e:
            LOGGER.error(f"Failed to generate tactic candidates: {e}")
            return []

    def _build_tactic_prompt(self, state: "TacticState", goal: "Goal") -> str:


        system_prompt = """You are an analytical and helpful assistant proficient in mathematics and the use of the Coq theorem prover. Your task is to create a complete proof for a given theorem using the Coq proof engine.

You'll receive:
- The theorem to prove
- Current successful proof steps
- Failed proof step attempts
- Current goal(s)

Interactively write proof steps until the theorem is proven.

# Output Format

Provide ONE proof step using the command: `/step [your_proof_step_here]`.

# Examples

Example 1:
Given Current Goal: `forall n : nat, n + 0 = n`
Response: `/step intros. rewrite -> Nat.add_0_r. reflexivity.`

Example 2:
Given Current Goal: `forall b : bool, b = true -> negb (negb b) = true`
Response: `/step intros. rewrite H. reflexivity.`

# Notes
- Focus on the logical structure of proofs
- Use standard tactics like `intros`, `apply`, `rewrite`, etc.
- Keep it simple and clear"""


        current_goals = "No goals available"
        if state.coq_instance and state.coq_instance.proof_context:
            if state.coq_instance.proof_context.fg_goals:

                from src.coq_serapy_util import obligation_to_str
                current_goals = obligation_to_str(state.coq_instance.proof_context.fg_goals[0])
            elif state.coq_instance.proof_context.all_goals:
                current_goals = f"{len(state.coq_instance.proof_context.all_goals)} goals remaining"


        context_str = ""
        if self.runner.project_context:
            context_str = f"\n\nHere are some useful definitions and lemmas:\n\n{self.runner.project_context[:]}"

        unsuccessful_str = "\n".join(state.previous_unsuccessful) if state.previous_unsuccessful else "None"

        user_prompt = f"""{system_prompt}

## Theorem and proof information

You have made {len(state.proof_tactics)} proof steps.

{context_str}

### Theorem

{goal.statement}

### Proof steps so far

{state.proof_tactics if state.proof_tactics else ['(no steps yet)']}

### Previous unsuccessful steps

DO NOT TRY ANY OF THESE - they have been tried and failed:

{unsuccessful_str}

### Current goal(s)

{current_goals}

Now provide the NEXT proof step using `/step [tactic]`."""

        return user_prompt

    def _parse_tactic_response(self, response: str) -> t.Optional[str]:

        if not response:
            return None


        pattern = r'/step\s+(.*?)(?:\n|$)'
        matches = re.findall(pattern, response, re.DOTALL)

        if matches:

            tactic = matches[0].strip()

            tactic = re.sub(r'```coq|```', '', tactic).strip()
            return tactic

        return None

    def _try_execute_tactic(
        self,
        state: "TacticState",
        tactic: str,
        goal: "Goal"
    ) -> t.Optional["TacticState"]:

        try:

            new_coq = Coq(
                lemma_location=self.runner.example.location,
                proposition_command=None
            )


            context_script = self.runner.proven_context.get_context_script()
            if context_script:
                context_with_admitted = re.sub(
                    r'Proof\..*?Qed\.',
                    'Proof. Admitted.',
                    context_script,
                    flags=re.DOTALL
                )
                new_coq.run_code(context_with_admitted)


            new_coq.run_command(goal.statement)
            for prev_tac in state.proof_tactics:
                new_coq.run_command(prev_tac)


            result = new_coq.run_command(tactic)


            if isinstance(result, CoqError):

                return None


            if new_coq.proof_context and new_coq.proof_context.all_goals:
                n_goals = len(new_coq.proof_context.all_goals)
            else:
                n_goals = 0

            new_state = self.TacticState(
                proof_tactics=state.proof_tactics + [tactic],
                coq_instance=new_coq,
                goals_remaining=n_goals,
                previous_unsuccessful=[]
            )

            return new_state

        except Exception as e:

            LOGGER.debug(f"Tactic execution failed: {tactic} - {e}")
            return None

    def _prune_beam(
        self,
        beam: t.List["TacticState"],
        beam_size: int,
        goal: "Goal"
    ) -> t.List["TacticState"]:

        if not self.config.leaf_enable_llm_sorting or len(beam) <= beam_size:

            sorted_beam = sorted(beam, key=lambda s: s.goals_remaining)
            return sorted_beam[:beam_size]


        sorted_beam = sorted(beam, key=lambda s: (s.goals_remaining, len(s.proof_tactics)))
        return sorted_beam[:beam_size]

    def _build_tactic_proof(self, tactics: t.List[str]) -> str:

        proof_body = "\n  ".join(tactics)
        return f"Proof.\n  {proof_body}\nQed."


def create_leaf_solver(runner: "RecursiveDecomposeRunner") -> LeafSolver:

    solver_type = runner.config.leaf_solver_type

    if solver_type == "cobblestone":
        return CobblestoneLeafSolver(runner)
    else:
        raise ValueError(f"Unknown leaf solver type: {solver_type}")
