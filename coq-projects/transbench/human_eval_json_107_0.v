Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint count_true_loop (arr : list bool) (index counter : Z) : Z :=
  match arr with
  | nil => counter
  | hd :: tl =>
      let new_counter := if hd then counter + 1 else counter in
      count_true_loop tl (index + 1) new_counter
  end.

Definition count_true (arr : list bool) : Z :=
  count_true_loop arr 0 0.

Definition count_boolean (seq : list bool) : Z :=
  Z.of_nat (length (filter (fun b => b) seq)).

Definition count_true_spec (arr : list bool) (res : Z) : Prop :=
  0 <= res <= Z.of_nat (length arr) /\
  count_boolean arr = res.

Theorem count_true_correct : forall (arr : list bool),
  count_true_spec arr (count_true arr).

Proof.
  Admitted.
