From Coq Require Import ZArith List Lia.
Import ListNotations.
Open Scope Z_scope.

Definition reverse (v : list Z) : list Z := rev v.

Definition reverse_spec (v res : list Z) : Prop :=
  length v = length res /\
  forall i : nat, (i < length v)%nat ->
    nth i res 0 = nth (length v - 1 - i) v 0.

Theorem reverse_correct : forall v : list Z,
  reverse_spec v (reverse v).
Proof.
  Admitted.
