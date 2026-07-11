#!/usr/bin/env python3


import unittest
import tempfile
import shutil
from pathlib import Path

from verus_to_coq_pipeline import (
    VerusParser,
    VerusProofStructure,
    CoqVerifier,
    PipelineConfig
)


class TestVerusParser(unittest.TestCase):


    def test_extract_verus_block(self):


        code = """"
        use vstd::prelude::*;
        fn main() {}
        
        verus!{
        
        #[verifier::loop_isolation(false)]
        fn func(n: usize, k: usize, a: Vec<i64>) -> (res: usize)  
            requires
                2 <= k <= n <= 100000,
                a@.len() == n,
                forall|i: int| 0 <= i < n ==> a@[i] > 0 && a@[i] <= n as i64,
                forall|i: int, j: int| 0 <= i < j < n ==> a@[i] != a@[j],
            ensures
                res <= n - 1,
        {
            let mut l: usize = 0;  
            let mut r: usize = 0;  
            let mut i: usize = 1;  
            while i < n  
            {  
                if a[i] < a[l] {  
                    l = i;  
                }  
                if a[i] > a[r] {  
                    r = i;  
                }  
                i += 1;  
            }  
            let ans: usize = if l > r {  
                n - 1 - l + r  
            } else {  
                r  
            };  
            return ans;  
        }  
        }
        """
        result = VerusParser.extract_verus_block(code)
        self.assertIn("fn func", result)

    def test_extract_invariants(self):

        code = """
        while i < n
            invariant 0 <= i <= n
            invariant sum >= 0
        {
            i = i + 1;
        }
        """
        invariants = VerusParser.extract_invariants(code)
        self.assertEqual(len(invariants), 2)
        self.assertIn("0 <= i <= n", invariants[0]["text"])
        self.assertIn("sum >= 0", invariants[1]["text"])

    def test_extract_asserts(self):

        code = """
        sum = sum + i;
        assert(sum >= 0);
        i = i + 1;
        assert(i <= n);
        """
        asserts = VerusParser.extract_asserts(code)
        self.assertEqual(len(asserts), 2)
        self.assertIn("sum >= 0", asserts[0]["text"])
        self.assertIn("i <= n", asserts[1]["text"])

    def test_identify_loop_contexts(self):

        code = """
        while i < n {
            sum = sum + i;
        }
        for j in 0..m {
            product = product * j;
        }
        """
        loops = VerusParser.identify_loop_contexts(code)
        self.assertEqual(len(loops), 2)
        self.assertEqual(loops[0]["type"], "while")
        self.assertEqual(loops[1]["type"], "for")

    def test_parse_function_complete(self):

        code = """
        verus! {
            fn sum_n(n: u32) -> u32
                requires n >= 0
                ensures result == n * (n + 1) / 2
            {
                let mut sum = 0;
                let mut i = 0;
                while i < n
                    invariant 0 <= i <= n
                    invariant sum == i * (i + 1) / 2
                {
                    i = i + 1;
                    sum = sum + i;
                    assert(sum == i * (i + 1) / 2);
                }
                sum
            }
        }
        """
        func = VerusParser.parse_function(code)

        self.assertIsNotNone(func)
        self.assertEqual(func.name, "sum_n")
        self.assertIn("requires", func.spec)
        self.assertIn("ensures", func.spec)
        self.assertEqual(len(func.proof_structure.invariants), 2)
        self.assertEqual(len(func.proof_structure.asserts), 1)


class TestCoqVerifier(unittest.TestCase):


    def setUp(self):

        self.config = PipelineConfig()
        self.verifier = CoqVerifier(self.config.coqc_path, self.config.coq_timeout)

    def tearDown(self):

        self.verifier.cleanup()

    def test_verify_valid_code(self):

        code = """
        Definition test_add (x y : Z) : Z := x + y.
        
        Theorem test_add_comm : forall x y, test_add x y = test_add y x.
        Proof.
          intros.
          unfold test_add.
          lia.
        Qed.
        """
        is_valid, msg = self.verifier.verify(code, allow_admitted=False)
        print(msg)
        self.assertTrue(is_valid, f"Valid code failed: {msg}")

    def test_verify_invalid_code(self):

        code = """
        Definition test_bad : Z := undefined_variable.
        """
        is_valid, msg = self.verifier.verify(code, allow_admitted=False)
        self.assertFalse(is_valid)
        self.assertIn("Error", msg)

    def test_verify_with_admitted(self):

        code = """
        Require Import ZArith.
        Require Import List.
        Require Import Bool.
        
        Open Scope Z_scope.
        
        Fixpoint set {A : Type} (l : list A) (n : nat) (value : A) : list A :=
          match l, n with
          | [], _ => []
          | _ :: xs, O => value :: xs
          | x :: xs, S n' => x :: set xs n' value
          end.
        
        Fixpoint reverse_loop (v : list Z) (n : nat) (length : nat) : list Z :=
          match n with
          | O => v
          | S n' =>
              if Nat.ltb (S n') (Nat.div2 length)
              then
                let x := nth n v 0 in
                let y := nth (length - 1 - n) v 0 in
                let v1 := set v n y in
                let v2 := set v1 (length - 1 - n) x in
                reverse_loop v2 n' length
              else v
          end.
        
        Definition reverse (v : list Z) : list Z :=
          let length := length v in
          reverse_loop v (length / 2) length.
        
        Definition reverse_spec (v : list Z) (res : list Z) : Prop :=
          length v = length res /\
          forall (i : nat), (Z.of_nat i < Z.of_nat (length v)) ->
            nth i res 0 = nth (length v - 1 - i) v 0.
        
        Theorem reverse_correct : forall (v : list Z), reverse_spec v (reverse v).
        Proof.
        Admitted.
        """

        is_valid, msg = self.verifier.verify(code, allow_admitted=True)
        self.assertTrue(is_valid, f"Code with Admitted failed: {msg}")


        is_valid, msg = self.verifier.verify(code, allow_admitted=False)
        self.assertFalse(is_valid)

    def test_verify_multiple_parts(self):

        part1 = "Definition x : Z := 42."
        part2 = "Definition y : Z := x + 1."
        part3 = "Theorem test : y = 43. Proof. unfold y, x. reflexivity. Qed."

        is_valid, msg = self.verifier.verify(part1, part2, part3, allow_admitted=False)
        self.assertTrue(is_valid, f"Multiple parts failed: {msg}")


class TestProofStructureExtraction(unittest.TestCase):


    def test_complex_loop_with_multiple_invariants(self):

        code = """
        fn binary_search(arr: &[i32], target: i32) -> Option<usize>
            requires is_sorted(arr)
        {
            let mut low = 0;
            let mut high = arr.len();
            
            while low < high
                invariant 0 <= low <= high <= arr.len()
                invariant forall |i: int| 0 <= i < low ==> arr[i] < target
                invariant forall |i: int| high <= i < arr.len() ==> arr[i] > target
            {
                let mid = (low + high) / 2;
                assert(low <= mid < high);
                
                if arr[mid] < target {
                    low = mid + 1;
                    assert(0 <= low <= high);
                } else if arr[mid] > target {
                    high = mid;
                    assert(0 <= low <= high);
                } else {
                    return Some(mid);
                }
            }
            None
        }
        """

        invariants = VerusParser.extract_invariants(code)
        asserts = VerusParser.extract_asserts(code)


        self.assertEqual(len(invariants), 3)


        self.assertEqual(len(asserts), 3)


        inv_texts = [inv["text"] for inv in invariants]
        self.assertTrue(any("0 <= low <= high" in text for text in inv_texts))
        self.assertTrue(any("forall" in text for text in inv_texts))

    def test_nested_loops(self):

        code = """
        fn matrix_multiply(a: &[[i32]], b: &[[i32]]) -> [[i32]]
        {
            let mut result = vec![];
            let mut i = 0;
            
            while i < a.len()
                invariant 0 <= i <= a.len()
            {
                let mut j = 0;
                while j < b[0].len()
                    invariant 0 <= j <= b[0].len()
                {
                    let mut sum = 0;
                    let mut k = 0;
                    while k < b.len()
                        invariant 0 <= k <= b.len()
                        invariant sum == partial_sum(a, b, i, j, k)
                    {
                        sum = sum + a[i][k] * b[k][j];
                        k = k + 1;
                    }
                    j = j + 1;
                }
                i = i + 1;
            }
            result
        }
        """

        invariants = VerusParser.extract_invariants(code)
        loops = VerusParser.identify_loop_contexts(code)


        self.assertEqual(len(loops), 3)


        self.assertEqual(len(invariants), 4)


class TestEndToEndScenarios(unittest.TestCase):


    def test_simple_function_parsing_to_verification(self):

        verus_code = """
        verus! {
            fn add(x: i32, y: i32) -> i32
                requires x >= 0
                requires y >= 0
                ensures result >= 0
            {
                x + y
            }
        }
        """


        func = VerusParser.parse_function(verus_code)
        self.assertIsNotNone(func)
        self.assertEqual(func.name, "add")


        coq_impl = """
        Open Scope Z_scope.
        Definition add (x y : Z) : Z := x + y.
        """

        coq_spec = """
        Definition add_spec (x y res : Z) : Prop :=
          x >= 0 /\ y >= 0 /\ res >= 0.
        
        Theorem add_correct :
          forall x y,
            x >= 0 -> y >= 0 ->
            add_spec x y (add x y).
        Proof.
        Admitted.
        """


        verifier = CoqVerifier("coqc", 60)
        is_valid, msg = verifier.verify(coq_impl, coq_spec, allow_admitted=True)
        verifier.cleanup()

        self.assertTrue(is_valid, f"End-to-end verification failed: {msg}")


def run_tests():

    print("=" * 70)
    print("Running Verus to Coq Pipeline Unit Tests")
    print("=" * 70)


    loader = unittest.TestLoader()
    suite = unittest.TestSuite()


    suite.addTests(loader.loadTestsFromTestCase(TestVerusParser))
    suite.addTests(loader.loadTestsFromTestCase(TestCoqVerifier))
    suite.addTests(loader.loadTestsFromTestCase(TestProofStructureExtraction))
    suite.addTests(loader.loadTestsFromTestCase(TestEndToEndScenarios))


    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)


    print("\n" + "=" * 70)
    print("Test Summary")
    print("=" * 70)
    print(f"Tests run: {result.testsRun}")
    print(f"Successes: {result.testsRun - len(result.failures) - len(result.errors)}")
    print(f"Failures: {len(result.failures)}")
    print(f"Errors: {len(result.errors)}")
    print("=" * 70)

    return result.wasSuccessful()


class TestMultiLineInvariantAndProofBlocks(unittest.TestCase):


    def test_multiline_invariant_extraction(self):

        code = """
        let mut temp_n = n;
        while temp_n > 0
            invariant
                0 <= temp_n <= n,
                1 <= n <= 100,
                temp_n <= n,
                (n - temp_n) % 2 == 0,
            decreases temp_n
        {
            temp_n -= 2;
        }
        """

        invariants = VerusParser.extract_invariants(code)


        self.assertEqual(len(invariants), 1)


        inv_text = invariants[0]["text"]
        self.assertIn("0 <= temp_n <= n", inv_text)
        self.assertIn("1 <= n <= 100", inv_text)
        self.assertIn("temp_n <= n", inv_text)
        self.assertIn("(n - temp_n) % 2 == 0", inv_text)


        self.assertNotIn("decreases", inv_text)

    def test_proof_block_removal(self):

        code = """
        let result = n == m;
        proof {
            assert(n == m ==> n == m); // This assertion is trivially true
        }
        return result;
        """

        cleaned = VerusParser.remove_proof_blocks(code)


        self.assertNotIn("proof", cleaned)
        self.assertNotIn("assert(n == m ==> n == m)", cleaned)


        self.assertIn("let result = n == m", cleaned)
        self.assertIn("return result", cleaned)

    def test_nested_proof_blocks(self):

        code = """
        let x = 5;
        proof {
            if (condition) {
                assert(x > 0);
            }
        }
        return x;
        """

        cleaned = VerusParser.remove_proof_blocks(code)


        self.assertNotIn("proof", cleaned)
        self.assertNotIn("assert", cleaned)


        self.assertIn("let x = 5", cleaned)
        self.assertIn("return x", cleaned)

    def test_parse_function_with_multiline_invariant_and_proof(self):

        code = """
        verus! {
            fn test_function(n: usize) -> bool
                requires n > 0
                ensures result == true
            {
                let mut temp_n = n;
                while temp_n > 0
                    invariant
                        0 <= temp_n <= n,
                        temp_n <= n,
                    decreases temp_n
                {
                    temp_n -= 1;
                }

                proof {
                    assert(temp_n == 0);
                }

                return true;
            }
        }
        """

        func = VerusParser.parse_function(code)

        self.assertIsNotNone(func)
        self.assertEqual(func.name, "test_function")


        self.assertEqual(len(func.proof_structure.invariants), 1)
        inv_text = func.proof_structure.invariants[0]["text"]
        self.assertIn("0 <= temp_n <= n", inv_text)
        self.assertIn("temp_n <= n", inv_text)


        self.assertNotIn("proof", func.implementation)
        self.assertNotIn("assert(temp_n == 0)", func.implementation)


        self.assertNotIn("invariant", func.implementation)


        self.assertIn("while temp_n > 0", func.implementation)
        self.assertIn("temp_n -= 1", func.implementation)
        self.assertIn("return true", func.implementation)

    def test_multiple_invariants_in_different_loops(self):

        code = """
        let mut i = 0;
        while i < n
            invariant 0 <= i <= n
        {
            i += 1;
        }

        let mut j = 0;
        while j < m
            invariant
                0 <= j <= m,
                j >= 0,
            decreases m - j
        {
            j += 1;
        }
        """

        invariants = VerusParser.extract_invariants(code)


        self.assertEqual(len(invariants), 2)


        self.assertIn("0 <= i <= n", invariants[0]["text"])


        inv2_text = invariants[1]["text"]
        self.assertIn("0 <= j <= m", inv2_text)
        self.assertIn("j >= 0", inv2_text)
        self.assertNotIn("decreases", inv2_text)


if __name__ == "__main__":
    import sys
    success = run_tests()
    sys.exit(0 if success else 1)
