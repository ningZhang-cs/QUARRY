import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import offline_replay
from src.llm import Usage
from src.llm.types import AssistantMessage, OpenaiChatPromptConfig
from src.strategy.recursive_decomposition.models import (
    Goal,
    ProofStack,
    ProvenContext,
    RecursiveDecomposeConfig,
    normalize_declaration_signature,
)
from src.strategy.recursive_decomposition.runner import (
    RecursiveDecomposeRunner,
    _admit_proofs,
    _parse_file_prefix_structure,
)
from src.strategy.recursive_decomposition.utils import rank_decomposition_candidates
from src.strategy.recursive_decomposition.weight_learning.mvp_learn_weights import (
    _features_from_hyps_goal,
    _features_from_statement,
    score_sublemma_features,
    sigmoid,
)


class PerExampleTimeoutError(TimeoutError):
    pass


class RunnerSystemPromptTest(unittest.TestCase):
    def setUp(self):
        self.runner = RecursiveDecomposeRunner.__new__(RecursiveDecomposeRunner)

    def test_decomposition_uses_block_protocol(self):
        messages = self.runner._build_llm_messages("prompt", response_mode="blocks")
        self.assertIn("[LEMMA]", messages[0].content)
        self.assertIn("[TARGET]", messages[0].content)

    def test_refinement_uses_pure_proof_protocol(self):
        messages = self.runner._build_llm_messages("prompt", response_mode="proof")
        self.assertIn("Start with Proof.", messages[0].content)
        self.assertNotIn("[LEMMA]", messages[0].content)
        self.assertNotIn("[TARGET]", messages[0].content)

    def test_safe_declaration_accepts_colon_without_leading_space(self):
        self.assertTrue(
            self.runner._is_safe_single_declaration(
                "Lemma lt_proper: Proper (eq ==> eq ==> iff) E.lt."
            )
        )

    def test_safe_declaration_accepts_parameter_telescope(self):
        self.assertTrue(
            self.runner._is_safe_single_declaration(
                "Lemma constant_color_colors {A} (s : S.t) c : "
                "forall i, S.In i s -> constant_color s c i = c."
            )
        )

    def test_safe_declaration_rejects_unbalanced_parameter_telescope(self):
        self.assertFalse(
            self.runner._is_safe_single_declaration(
                "Lemma malformed (A : Type : forall x : A, x = x."
            )
        )

    def test_safe_declaration_still_rejects_extra_commands(self):
        self.assertFalse(
            self.runner._is_safe_single_declaration(
                "Lemma harmless: True. Axiom manufactured : False."
            )
        )

    def test_verified_api_context_is_cached_per_goal(self):
        self.runner.project_context = "project context"
        self.runner._verified_api_context = {}
        self.runner._get_or_create_verifier_coq = lambda: SimpleNamespace(
            check=lambda _: None
        )

        with patch(
            "src.strategy.recursive_decomposition.runner.format_verified_api_context",
            side_effect=lambda _check, source: source,
        ) as formatter:
            first = self.runner._get_verified_api_context("Lemma first : True.")
            second = self.runner._get_verified_api_context("Lemma second : True.")
            first_again = self.runner._get_verified_api_context("Lemma first : True.")

        self.assertNotEqual(first, second)
        self.assertEqual(first, first_again)
        self.assertEqual(formatter.call_count, 2)

    def test_parse_decomposition_strips_lemma_proof_and_keeps_target_proof_with_using(self):
        response = (
            "[LEMMA]\n"
            "Lemma aux_one : forall n : nat, n = n.\n"
            "Proof with rewrite Nat.add_0_r; auto.\n"
            "  intros n. reflexivity.\n"
            "Qed.\n"
            "[END]\n"
            "[TARGET]\n"
            "Theorem goal_t : True.\n"
            "Proof using.\n"
            "  exact I.\n"
            "Qed.\n"
            "[END]"
        )
        lemmas, target_pair = self.runner._parse_decomposition(response)
        self.assertEqual(len(lemmas), 1)
        self.assertEqual(lemmas[0][0], "Lemma aux_one : forall n : nat, n = n.")
        self.assertEqual(lemmas[0][1], "")
        self.assertTrue(self.runner._is_safe_single_declaration(lemmas[0][0]))
        self.assertIsNotNone(target_pair)
        self.assertEqual(target_pair[0], "Theorem goal_t : True.")
        self.assertTrue(target_pair[1].startswith("Proof using."))

    def test_parse_decomposition_statement_only_lemma_has_empty_proof(self):
        response = (
            "[LEMMA]\n"
            "Lemma aux_stmt_only : True.\n"
            "[END]\n"
            "[TARGET]\n"
            "Theorem target_t : True.\n"
            "Proof. exact aux_stmt_only. Qed.\n"
            "[END]"
        )
        lemmas, target_pair = self.runner._parse_decomposition(response)
        self.assertEqual(lemmas, [("Lemma aux_stmt_only : True.", "")])
        self.assertIsNotNone(target_pair)
        self.assertEqual(target_pair[0], "Theorem target_t : True.")

    def test_hardened_parser_handles_unclosed_tags_trailing_prose_and_untagged(self):
        unclosed = (
            "[LEMMA]\n"
            "Lemma aux_one : True\n"
            "Proof. exact I. Qed. trailing text\n"
            "[TARGET]\n"
            "Theorem goal_t : True\n"
            "Proof. exact aux_one. Qed.\n"
            "Done!"
        )
        lemmas, target_pair = self.runner._parse_decomposition(unclosed)
        self.assertEqual(len(lemmas), 1)
        self.assertEqual(lemmas[0][0], "Lemma aux_one : True.")
        self.assertEqual(lemmas[0][1], "")
        self.assertIsNotNone(target_pair)
        self.assertEqual(target_pair[0], "Theorem goal_t : True.")
        self.assertTrue(target_pair[1].endswith("Qed."))

        untagged = "Theorem direct_t : True.\nProof.\n  exact I.\nQed.\nHope this helps."
        u_lemmas, u_target = self.runner._parse_decomposition(untagged)
        self.assertEqual(u_lemmas, [])
        self.assertIsNotNone(u_target)
        self.assertEqual(u_target[0], "Theorem direct_t : True.")
        self.assertTrue(u_target[1].endswith("Qed."))

    def test_auto_rename_colliding_lemmas_updates_references(self):
        self.runner.file_lemma_names = ["existing_lem"]
        self.runner.proven_context = ProvenContext()
        self.runner.proven_context.add("Lemma proven_lem : True.", "Proof. exact I. Qed.")
        self.runner._rename_counter = 0

        lemmas = [
            ("Lemma existing_lem : True.", "Proof. exact I. Qed."),
            (
                "Lemma proven_lem : True /\\ True.",
                "Proof. split; [exact existing_lem | exact existing_lem_extra]. Qed.",
            ),
        ]
        target = (
            "Theorem main_t : True.",
            "Proof. pose proof proven_lem. exact existing_lem. Qed.",
        )

        renamed_lemmas, renamed_target = self.runner._auto_rename_colliding_lemmas(
            lemmas, target
        )
        self.assertEqual(
            renamed_lemmas[0][0], "Lemma existing_lem__qaux_1 : True."
        )
        self.assertEqual(
            renamed_lemmas[1][0], "Lemma proven_lem__qaux_2 : True /\\ True."
        )
        self.assertIn("exact existing_lem__qaux_1", renamed_lemmas[1][1])
        self.assertIn("exact existing_lem_extra", renamed_lemmas[1][1])
        self.assertIn("pose proof proven_lem__qaux_2", renamed_target[1])
        self.assertIn("exact existing_lem__qaux_1", renamed_target[1])

    def test_prune_unused_lemmas_removes_dead_and_keeps_transitive_stmt_deps(self):
        lemmas = [
            ("Lemma aux_dep : True.", "Proof. exact I. Qed."),
            ("Lemma aux_dead : False.", "Proof. Qed."),
            ("Lemma aux_used : aux_dep = aux_dep.", "Proof. reflexivity. Qed."),
        ]
        target = ("Theorem main_t : True.", "Proof. pose proof aux_used. exact I. Qed.")
        pruned = self.runner._prune_unused_lemmas(lemmas, target)
        names = [self.runner._extract_decl_name_from_statement(st) for st, _ in pruned]
        self.assertEqual(names, ["aux_dep", "aux_used"])

    def test_same_declaration_body_normalizes_unicode(self):
        expected = "Theorem t : forall x y : nat, x <= y -> x <> y /\\ ~ False."
        actual = "Lemma t2 : ∀ x y : nat, x ≤ y → x ≠ y ∧ ¬ False."
        self.assertTrue(self.runner._same_declaration_body(expected, actual))

    def test_admit_proofs_handles_proof_with_and_defined(self):
        script = (
            "Lemma a : True.\n"
            "Proof with auto.\n  exact I.\nDefined.\n\n"
            "Lemma b : True.\n"
            "Proof using.\n  exact I.\nQed."
        )
        admitted = _admit_proofs(script)
        self.assertEqual(admitted.count("Proof. Admitted."), 2)
        self.assertNotIn("exact I.", admitted)

    def test_parse_file_prefix_structure_tracks_sections_and_strips_proofs(self):
        fake_commands = [
            "Require Import List.",
            "Open Scope positive_scope.",
            "Section Closed.",
            "Variable hidden_var : nat.",
            "End Closed.",
            "Section Active.",
            "Variable active_var : nat.",
            "Definition my_def x := x + 1.",
            "Lemma prec_one : my_def active_var = active_var + 1.",
            "Proof with auto.",
            "  unfold my_def.",
            "  reflexivity.",
            "Qed.",
            "Lemma prec_two : True.",
            "Proof I.",
            "Lemma prec_three : active_var = active_var.",
            "Proof.",
            "  reflexivity.",
            "Qed.",
        ]
        fake_location = SimpleNamespace(file_commands=lambda _prop=None: fake_commands)
        parsed = _parse_file_prefix_structure(fake_location, "Theorem target : True.")

        self.assertEqual(parsed["imports"], ["Require Import List."])
        self.assertEqual(parsed["open_scopes"], ["Open Scope positive_scope."])
        self.assertEqual(parsed["active_section_names"], ["Active"])
        self.assertIn("Variable active_var : nat.", parsed["active_section_lines"])
        self.assertNotIn("Variable hidden_var : nat.", parsed["active_section_lines"])
        self.assertEqual(
            parsed["lemma_names_before"], ["prec_one", "prec_two", "prec_three"]
        )
        self.assertEqual(len(parsed["local_defs"]), 1)
        self.assertEqual(parsed["local_defs"][0][0], "my_def")

    def test_notations_off_features_and_cmp_ops(self):
        hyps = [
            "H1 : and (Nat.le a b) (not (Logic.eq a c))",
            "H2 : let f := fun x => x in ex (fun y => or (lt y a) (ge y b))",
        ]
        goal = "forall _ : Logic.eq a b, not (and (le a b) (iff P Q))"
        feats = _features_from_hyps_goal(hyps, goal, num_goals=1, goals=[goal])

        self.assertEqual(feats["forall_left"], 0.0)
        self.assertEqual(feats["goal_arrow"], 1.0)
        self.assertGreaterEqual(feats["goal_logic_ops"], 3.0)
        self.assertGreaterEqual(feats["hyp_logic_ops_total"], 4.0)
        self.assertEqual(feats["cmp_ops"], 6.0)
        self.assertEqual(feats["is_contra_goal"], 0.0)

        contra = _features_from_hyps_goal([], "not (Logic.eq a b)")
        self.assertEqual(contra["is_contra_goal"], 1.0)

        stmt_feats = _features_from_statement(
            "Lemma t : forall x, match x with | 0 => True | S _ => True end."
        )
        self.assertEqual(stmt_feats["stmt_cmp_ops"], 0.0)
        self.assertEqual(stmt_feats["stmt_is_eq_goal"], 0.0)

    def test_per_example_timeout_propagates_without_retry(self):
        self.runner.config = RecursiveDecomposeConfig(enable_hammer=True)
        self.runner.proven_context = ProvenContext()
        self.runner._coq_call_max_retries = 3
        self.runner._verifier_coq = None
        self.runner._intros_state_cache = {}
        self.runner._intros_state_meta_cache = {}
        self.runner._intros_difficulty_runs = 0
        self.runner._verifier_runs = 0

        calls = {"count": 0}

        def raise_timeout():
            calls["count"] += 1
            raise PerExampleTimeoutError("hard timeout")

        self.runner._get_or_create_verifier_coq = raise_timeout

        with self.assertRaises(PerExampleTimeoutError):
            self.runner._verify_proof(
                Goal(statement="Lemma t : True."), "Proof. exact I. Qed."
            )
        self.assertEqual(calls["count"], 1)

        with self.assertRaises(PerExampleTimeoutError):
            self.runner._get_intros_proof_state("Lemma t : True.")
        self.assertEqual(calls["count"], 2)

    def test_zero_lemma_candidate_beats_negative_scored_decomposition(self):
        cands = [
            (
                [("Lemma aux_sub : True.", "Proof. exact I. Qed.")],
                ("Theorem t : True.", "Proof. exact aux_sub. Qed."),
                1,
                1,
            ),
            (
                [],
                ("Theorem t : True.", "Proof. exact I. Qed."),
                2,
                1,
            ),
        ]
        weighted = rank_decomposition_candidates(
            cands,
            difficulty_fn=lambda _: -5.0,
            aggregation="max",
            ranking_strategy="weighted",
        )
        self.assertEqual(weighted[0][2], 2)
        self.assertEqual(weighted[0][0], [])

        rand_ranked = rank_decomposition_candidates(
            cands,
            difficulty_fn=lambda _: -5.0,
            aggregation="max",
            ranking_strategy="random",
            random_seed=42,
        )
        self.assertEqual(rand_ranked[0][2], 2)

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            (td / "nodes.jsonl").write_text(
                json.dumps(
                    {
                        "record_type": "node",
                        "node_id": "n0",
                        "depth": 0,
                        "example_name": "ex",
                        "goal_statement": "Theorem t : True.",
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            (td / "candidates.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "record_type": "candidate",
                                "node_id": "n0",
                                "candidate_id": "c_neg",
                                "is_valid": True,
                                "lemmas": ["Lemma missing : False."],
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "score",
                                "candidate_id": "c_neg",
                                "scores": {"aggregation_score": -10.0},
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "candidate",
                                "node_id": "n0",
                                "candidate_id": "c_direct",
                                "is_valid": True,
                                "lemmas": [],
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "score",
                                "candidate_id": "c_direct",
                                "scores": {"aggregation_score": 0.0},
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            rep = offline_replay.replay_single(td, budget_b=1, ranking_strategy="weighted")
            self.assertTrue(rep["policy_solved"])

    def test_request_budget_tail_clamp(self):
        self.runner.max_requests_per_example = 10
        self.runner._request_budget_used = 6
        self.runner._request_budget_exhausted = False
        seen_n = []

        def fake_chat(_messages, cfg):
            seen_n.append(cfg.n)
            return [AssistantMessage(content="ok") for _ in range(cfg.n)], Usage(name="u")

        with patch(
            "src.strategy.recursive_decomposition.runner.chat",
            side_effect=fake_chat,
        ):
            cfg = OpenaiChatPromptConfig(model="m", n=8, temperature=1.0)
            res, _ = self.runner._chat_code_with_tool_fallback("p", cfg)
            self.assertEqual(seen_n, [4])
            self.assertEqual(len(res), 4)
            self.assertEqual(self.runner._request_budget_used, 10)
            self.assertFalse(self.runner._request_budget_exhausted)

            res2, _ = self.runner._chat_code_with_tool_fallback("p", cfg)
            self.assertEqual(res2, [])
            self.assertTrue(self.runner._request_budget_exhausted)

    def test_ancestor_stack_detects_multistep_cycle(self):
        self.runner.stack = ProofStack()
        self.runner.stack.push(
            Goal(statement="Theorem root (x : nat) : x = x.", depth=0)
        )
        self.runner.stack.push(
            Goal(statement="Lemma mid : forall y : nat, y + 0 = y.", depth=1)
        )
        msg = self.runner._check_circular_decomposition(
            [("Lemma aux_cycle (x : nat) : x = x.", "")],
            "Lemma mid : forall y : nat, y + 0 = y.",
        )
        self.assertIsNotNone(msg)
        self.assertIn("Circular decomposition", msg)

    def test_verify_decomposition_checks_canonical_expected_target_directly(self):
        self.runner.stack = ProofStack()
        verified_goals = []

        def fake_verify(goal, proof, setup_commands=None, prerequisite_lemmas=None):
            verified_goals.append((goal.statement, proof))
            return True, "ok", None

        self.runner._verify_proof = fake_verify
        expected = "Lemma foo (x : nat) : x = x."
        target_pair = ("Lemma foo : forall x : nat, x = x.", "Proof. reflexivity. Qed.")
        ok, _ = self.runner._verify_decomposition(
            [], target_pair, depth=0, attempt=1, expected_target_statement=expected
        )
        self.assertTrue(ok)
        self.assertEqual(verified_goals, [(expected, "Proof. reflexivity. Qed.")])

    def test_try_hammer_runs_pure_hammer_and_reco_replay_fallback(self):
        self.runner.config = RecursiveDecomposeConfig(
            enable_hammer=True, hammer_timeout=10
        )
        self.runner._hammer_preamble_loaded = True
        self.runner._last_hammer_reconstruction = None
        goal = Goal(statement="Lemma t : forall n : nat, n = n.", depth=1)

        seen_proofs = []

        def hammer_bad_reco(_goal, proof, _setup=None):
            seen_proofs.append(proof)
            if "hammer." in proof:
                self.runner._last_hammer_reconstruction = "broken_tactic."
                return True, "ok", None
            return False, "fail", None

        self.runner._verify_proof = hammer_bad_reco
        ok2, proof2 = self.runner._try_hammer(goal)
        self.assertTrue(ok2)
        self.assertEqual(proof2, "Proof.\n hammer.\nQed.")
        self.assertEqual(seen_proofs[0], "Proof.\n hammer.\nQed.")
        self.assertTrue(any("broken_tactic." in p for p in seen_proofs))

        seen_proofs.clear()

        def hammer_good_reco(_goal, proof, _setup=None):
            seen_proofs.append(proof)
            if "hammer." in proof:
                self.runner._last_hammer_reconstruction = "sauto."
                return True, "ok", None
            if "sauto." in proof:
                return True, "ok", None
            return False, "fail", None

        self.runner._verify_proof = hammer_good_reco
        ok3, proof3 = self.runner._try_hammer(goal)
        self.assertTrue(ok3)
        self.assertEqual(proof3, "Proof.\n sauto.\nQed.")

    def test_hammer_runs_first_and_signature_cache_reuses(self):
        self.runner.config = RecursiveDecomposeConfig(
            enable_hammer=True, enable_refinement=False
        )
        self.runner.stack = ProofStack()
        self.runner.proven_context = ProvenContext()
        self.runner._verified_lemma_cache = {}
        self.runner._trace_enabled = False
        self.runner._request_budget_exhausted = False
        self.runner.max_minutes_per_example = None
        self.runner.goal_failure_count = {}

        events = []

        def fake_hammer(goal):
            events.append(("hammer", goal.statement))
            return True, "Proof.\n sauto.\nQed."

        def fake_verify(goal, proof, setup_commands=None, prerequisite_lemmas=None):
            events.append(("verify", goal.statement, proof))
            return True, "ok", None

        self.runner._try_hammer = fake_hammer
        self.runner._verify_proof = fake_verify

        g1 = Goal(
            statement="Lemma aux_a : forall x : nat, x = x.",
            proof="Proof. reflexivity. Qed.",
            depth=1,
        )
        self.assertTrue(self.runner._solve_goal_dfs(g1))
        self.assertEqual(events, [("hammer", g1.statement)])
        sig = normalize_declaration_signature(g1.statement)
        self.assertIn(sig, self.runner._verified_lemma_cache)

        g2 = Goal(
            statement="Lemma aux_b : ∀ x : nat, x = x.",
            proof="",
            depth=1,
        )
        self.assertTrue(self.runner._solve_goal_dfs(g2))
        self.assertTrue(self.runner.proven_context.contains(g2.statement))
        self.assertEqual(len(events), 2)
        self.assertEqual(events[1][0], "verify")

    def test_difficulty_score_is_bounded_in_unit_interval_and_monotone(self):
        model = {
            "weights": {"goal_len": 0.1, "stmt_is_eq_goal": -2.5},
            "intercept": -1.0,
        }
        easy_feats = {"goal_len": 2.0, "stmt_is_eq_goal": 1.0}
        hard_feats = {"goal_len": 40.0, "stmt_is_eq_goal": 0.0}
        s_easy = score_sublemma_features(easy_feats, model)
        s_hard = score_sublemma_features(hard_feats, model)
        self.assertGreater(s_easy, 0.0)
        self.assertLess(s_easy, 1.0)
        self.assertGreater(s_hard, 0.0)
        self.assertLess(s_hard, 1.0)
        self.assertLess(s_easy, s_hard)
        self.assertAlmostEqual(s_easy, sigmoid(-1.0 + 0.2 - 2.5), places=12)
        self.assertAlmostEqual(s_hard, sigmoid(-1.0 + 4.0), places=12)

    def test_offline_replay_recomputes_aggregation_dedups_and_respects_final_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            (td / "nodes.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "record_type": "node",
                                "node_id": "n0",
                                "depth": 0,
                                "example_name": "ex",
                                "goal_statement": "Theorem t : True.",
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "node",
                                "node_id": "n_a1",
                                "depth": 1,
                                "example_name": "ex",
                                "goal_statement": "Lemma a1 : True.",
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "node",
                                "node_id": "n_a2",
                                "depth": 1,
                                "example_name": "ex",
                                "goal_statement": "Lemma a2 : True.",
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "node",
                                "node_id": "n_b1",
                                "depth": 1,
                                "example_name": "ex",
                                "goal_statement": "Lemma b1 : True.",
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            (td / "candidates.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "record_type": "candidate",
                                "node_id": "n0",
                                "candidate_id": "c_two",
                                "response_idx": 1,
                                "is_valid": True,
                                "lemmas": ["Lemma a1 : True.", "Lemma a2 : True."],
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "candidate",
                                "node_id": "n0",
                                "candidate_id": "c_two",
                                "response_idx": 1,
                                "is_valid": True,
                                "lemmas": ["Lemma a1 : True.", "Lemma a2 : True."],
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "score",
                                "candidate_id": "c_two",
                                "scores": {
                                    "aggregation": "max",
                                    "aggregation_score": 0.6,
                                    "lemma_difficulties": [0.5, 0.6],
                                    "std_difficulty": 0.05,
                                    "total_difficulty": 1.1,
                                },
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "candidate",
                                "node_id": "n0",
                                "candidate_id": "c_one",
                                "response_idx": 2,
                                "is_valid": True,
                                "lemmas": ["Lemma b1 : True."],
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "score",
                                "candidate_id": "c_one",
                                "scores": {
                                    "aggregation": "max",
                                    "aggregation_score": 0.7,
                                    "lemma_difficulties": [0.7],
                                    "std_difficulty": 0.0,
                                    "total_difficulty": 0.7,
                                },
                            }
                        ),
                        json.dumps(
                            {
                                "record_type": "candidate",
                                "node_id": "n_b1",
                                "candidate_id": "c_b1_ok",
                                "is_valid": True,
                                "lemmas": [],
                            }
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            rep_max = offline_replay.replay_single(
                td, budget_b=1, ranking_strategy="weighted", ranking_aggregation="max"
            )
            rep_sum = offline_replay.replay_single(
                td, budget_b=1, ranking_strategy="weighted", ranking_aggregation="sum"
            )
            self.assertFalse(rep_max["policy_solved"])
            self.assertTrue(rep_sum["policy_solved"])

            with open(td / "candidates.jsonl", "a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "record_type": "final_verify",
                            "root_candidate_id": "c_one",
                            "verified": False,
                        }
                    )
                    + "\n"
                )
            rep_sum_fail = offline_replay.replay_single(
                td, budget_b=1, ranking_strategy="weighted", ranking_aggregation="sum"
            )
            self.assertFalse(rep_sum_fail["policy_solved"])
            self.assertTrue(rep_sum_fail.get("final_verify_failed"))


if __name__ == "__main__":
    unittest.main()
