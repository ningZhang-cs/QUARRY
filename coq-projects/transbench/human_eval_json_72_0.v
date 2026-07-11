From Coq Require Import List.
From Coq Require Import ZArith.
Import ListNotations.
Open Scope Z_scope.

Fixpoint contains_k_aux (arr : list Z) (k : Z) (index : nat) : bool :=
  match arr with
  | [] => false
  | h :: t =>
    if Z.eqb h k then true
    else contains_k_aux t k (S index)
  end.

Definition contains_k (arr : list Z) (k : Z) : bool :=
  contains_k_aux arr k 0.

Definition contains_k_spec (arr : list Z) (k : Z) (res : bool) : Prop :=
  res = true <-> (exists (i : nat), (i < length arr)%nat /\ nth i arr 0%Z = k).

Theorem contains_k_correct : forall (arr : list Z) (k : Z), contains_k_spec arr k (contains_k arr k).

Proof.
  Admitted.
