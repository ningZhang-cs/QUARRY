From Coq Require Import ZArith.ZArith.
From Coq Require Import List.
From Coq Require Import Bool.

Import ListNotations.
Open Scope Z_scope.

Fixpoint contains_aux (arr : list Z) (key : Z) (i : nat) : bool :=
  match arr with
  | [] => false
  | x :: xs =>
      if Z.eqb x key then
        true
      else
        contains_aux xs key (S i)
  end.

Definition contains (arr : list Z) (key : Z) : bool :=
  contains_aux arr key 0.

Definition in_list (arr : list Z) (key : Z) : Prop :=
  exists i : nat, (i < length arr)%nat /\ nth i arr 0%Z = key.

Definition contains_spec (arr : list Z) (key : Z) (res : bool) : Prop :=
  res = true <-> in_list arr key.

Theorem contains_correct : forall (arr : list Z) (key : Z),
  contains_spec arr key (contains arr key).

Proof.
  Admitted.
