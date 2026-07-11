Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint count_true_loop (arr : list bool) (index : Z) (counter : Z) : Z :=
  match arr with
  | nil => counter
  | cons hd tl =>
      if hd
      then count_true_loop tl (index + 1) (counter + 1)
      else count_true_loop tl (index + 1) counter
  end.

Definition count_true (arr : list bool) : Z :=
  count_true_loop arr 0 0.

Definition count_boolean (seq : list bool) : Z :=
  Z.of_nat (length (filter (fun x => x) seq)).

Definition count_true_spec (arr : list bool) (res : Z) : Prop :=
  0 <= res <= Z.of_nat (length arr) /\
  res = count_boolean arr.

Theorem count_true_correct : forall (arr : list bool),
  count_true_spec arr (count_true arr).

Proof.
  Admitted.
