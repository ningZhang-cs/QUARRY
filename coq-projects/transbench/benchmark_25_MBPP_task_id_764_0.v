Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Ascii.
Require Import String.
Import ListNotations.

Open Scope Z_scope.
Open Scope char_scope.

Fixpoint count_digits_loop (text : list ascii) (index : Z) (count : Z) : Z :=
  match text with
  | [] => count
  | h :: t =>
      if andb (Z.leb 48 (Z.of_N (N_of_ascii h))) 
              (Z.leb (Z.of_N (N_of_ascii h)) 57)
      then count_digits_loop t (index + 1) (count + 1)
      else count_digits_loop t (index + 1) count
  end.

Definition count_digits (text : list ascii) : Z :=
  count_digits_loop text 0 0.

Definition is_digit (c : ascii) : bool :=
  let n := Z.of_N (N_of_ascii c) in
  andb (Z.leb 48 n) (Z.leb n 57).

Fixpoint count_digits_recursively (seq : list ascii) : Z :=
  match seq with
  | [] => 0
  | h :: t => 
      count_digits_recursively t + (if is_digit h then 1 else 0)
  end.

Definition count_digits_spec (text : list ascii) (res : Z) : Prop :=
  0 <= res <= Z.of_nat (List.length text) /\
  count_digits_recursively text = res.

Theorem count_digits_correct : forall (text : list ascii),
  count_digits_spec text (count_digits text).

Proof.
  Admitted.
