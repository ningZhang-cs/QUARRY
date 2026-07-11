From Coq Require Import ZArith List Lia.
Import ListNotations.
Open Scope Z_scope.

Fixpoint sum_lists (a b : list Z) : list Z :=
  match a, b with
  | x :: xs, y :: ys => (x + y) :: sum_lists xs ys
  | _, _ => []
  end.

Definition sum_pre (a b : list Z) : Prop :=
  (length a <= 100)%nat /\
  length a = length b /\
  forall i : nat, (i < length a)%nat ->
    nth i a 0 + nth i b 0 < 1000.

Definition sum_spec (a b res : list Z) : Prop :=
  length res = length a /\
  forall i : nat, (i < length a)%nat ->
    nth i res 0 = nth i a 0 + nth i b 0.

Theorem sum_correct : forall (a b : list Z),
  sum_pre a b -> sum_spec a b (sum_lists a b).
Proof.
  Admitted.
