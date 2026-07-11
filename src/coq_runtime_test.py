import os
from pathlib import Path
import unittest
from unittest.mock import patch

from src.coq_runtime import (
    base_verification_commands,
    coq_failure_guidance,
    environment_preamble,
    format_verified_api_context,
    get_coq_runtime_profile,
    relevant_api_candidates,
)


class CoqRuntimeProfileTest(unittest.TestCase):
    def test_declared_switch_without_override(self):
        with patch.dict(os.environ, {}, clear=True):
            profile = get_coq_runtime_profile("8.10", enable_hammer=False)

        self.assertEqual(profile.switch_name, "coq-8.10")
        self.assertEqual(profile.effective_version, "8.10")
        self.assertFalse(profile.switch_is_override)
        self.assertIn("Require Import Lia.", profile.verification_commands)
        self.assertNotIn(
            "From Hammer Require Import Hammer.", profile.verification_commands
        )

    def test_runtime_override_metadata_is_explicit_but_prompt_is_compact(self):
        with patch.dict(os.environ, {"QUARRY_COQ_SWITCH": "coq-8.20"}, clear=True):
            profile = get_coq_runtime_profile("8.12", enable_hammer=True)

        self.assertEqual(profile.declared_version, "8.12")
        self.assertEqual(profile.effective_version, "8.20")
        self.assertTrue(profile.switch_is_override)
        rendered = profile.render_for_prompt()
        self.assertIn("Coq 8.20.", rendered)
        self.assertNotIn("8.12", rendered)
        self.assertNotIn("override", rendered)
        self.assertIn("lia=on", rendered)
        self.assertIn("hammer=on", rendered)
        self.assertLess(len(rendered), 160)

        metadata = profile.to_json()
        self.assertEqual(metadata["declared_coq_version"], "8.12")
        self.assertEqual(metadata["active_switch"], "coq-8.20")
        self.assertTrue(metadata["switch_is_override"])

    def test_environment_and_verifier_share_base_commands(self):
        preamble = environment_preamble()
        for command in base_verification_commands():
            self.assertEqual(preamble.count(command), 1)
        self.assertIn("From Hammer Require Import Hints.", preamble)

    def test_legacy_cvc4_backend_can_be_disabled_explicitly(self):
        with patch.dict(
            os.environ, {"QUARRY_DISABLE_HAMMER_CVC4": "1"}, clear=True
        ):
            profile = get_coq_runtime_profile("8.13", enable_hammer=True)
            commands = profile.verification_commands

        self.assertIn("Unset Hammer CVC4.", commands)


class CoqFailureGuidanceTest(unittest.TestCase):
    def test_goal_closure_guidance(self):
        guidance = coq_failure_guidance(
            "Attempt to save an incomplete proof; token: Qed."
        )
        self.assertIn("Failure category: goal-closure", guidance)
        self.assertIn("missing closing step", guidance)

    def test_identifier_guidance(self):
        guidance = coq_failure_guidance(
            "The reference ZSort.sort_sorted was not found in the current environment"
        )
        self.assertIn("Failure category: identifier", guidance)
        self.assertIn("Do not invent", guidance)

    def test_syntax_guidance_uses_portable_induction(self):
        guidance = coq_failure_guidance("Syntax error: expected ltac_use_default")
        self.assertIn("Failure category: syntax", guidance)
        self.assertIn("revert y; induction x", guidance)


class VerifiedApiContextTest(unittest.TestCase):
    def test_candidates_are_goal_specific(self):
        candidates = relevant_api_candidates(
            "Definition f xs := rev xs ++ xs. Definition g := find p xs."
        )
        self.assertIn("rev_nth", candidates)
        self.assertIn("app_assoc", candidates)
        self.assertIn("find_some", candidates)
        self.assertNotIn("WF.add_o", candidates)

    def test_wigderson_and_coqgym_hint_groups(self):
        wig_candidates = relevant_api_candidates(
            "Lemma t : forall g v, S.In v (adj g v) -> M.find v g = None."
        )
        self.assertIn("WF.add_o", wig_candidates)
        self.assertIn("SP.FM.add_iff", wig_candidates)

        coqgym_candidates = relevant_api_candidates(
            "Lemma r : forall x y : R, Rle x y -> Included U A B."
        )
        self.assertIn("Extensionality_Ensembles", coqgym_candidates)
        self.assertIn("Rle_trans", coqgym_candidates)

    def test_only_successfully_checked_entries_are_rendered(self):
        def fake_check(identifier: str):
            if identifier in {"rev_nth", "length_rev"}:
                return f"{identifier} : checked_signature"
            return None

        card = format_verified_api_context(
            fake_check,
            "Definition my_rev xs := rev xs.",
        )
        self.assertIn("rev_nth : checked_signature", card)
        self.assertIn("length_rev : checked_signature", card)
        self.assertNotIn("app_assoc", card)

    def test_empty_verified_api_context_returns_none_sentinel(self):
        card = format_verified_api_context(lambda _: None, "Lemma t : True.")
        self.assertEqual(card, "(none)")


class PromptTemplateContractTest(unittest.TestCase):
    def test_all_prompt_templates_render_with_runtime_contract(self):
        prompt_dir = (
            Path(__file__).parent / "evaluation" / "recursive_decompose" / "prompts"
        )
        common = {
            "coq_runtime_profile": "runtime",
            "verified_api_context": "api",
            "coq_definitions": "definitions",
            "proven_context": "proven",
            "target_statement": "Theorem t : True.",
            "ancestor_goals": "none",
            "proof_state": "goal: True",
            "scope_and_section_notes": "scope-notes",
        }

        decompose = (prompt_dir / "decompose_proof.txt").read_text(encoding="utf-8")
        rendered_decompose = decompose.format(**common, goal_depth=0)
        self.assertIn("runtime", rendered_decompose)
        self.assertIn("api", rendered_decompose)
        self.assertIn("scope-notes", rendered_decompose)

        direct = (prompt_dir / "direct_proof.txt").read_text(encoding="utf-8")
        rendered_direct = direct.format(**common)
        self.assertIn("runtime", rendered_direct)
        self.assertIn("api", rendered_direct)
        self.assertIn("scope-notes", rendered_direct)

        refinement = (prompt_dir / "refinement_prompt.txt").read_text(encoding="utf-8")
        rendered_refinement = refinement.format(
            constructed_script="Theorem t : True. Proof. fail. Qed.",
            proof_state="goal: True",
            error_message="failure",
            failure_guidance="guidance",
            coq_runtime_profile="runtime",
            verified_api_context="api",
        )
        self.assertIn("guidance", rendered_refinement)
        self.assertIn("runtime", rendered_refinement)


if __name__ == "__main__":
    unittest.main()
