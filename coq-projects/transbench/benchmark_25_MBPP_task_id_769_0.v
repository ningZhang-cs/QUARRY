Require Import ZArith.
Require Import List.
Require Import Bool.
Import ListNotations.
Open Scope Z_scope.

Fixpoint contains_aux (arr : list Z) (key : Z) (index : nat) : bool :=
  match arr with
  | [] => false
  | h :: t =>
      if Z.eqb h key
      then true
      else contains_aux t key (S index)
  end.

Definition contains (arr : list Z) (key : Z) : bool :=
  contains_aux arr key 0.

Definition exists_in_list (arr : list Z) (key : Z) : Prop :=
  exists (i : nat), (Z.of_nat i) < Z.of_nat (length arr) /\ nth i arr 0%Z = key.

Definition contains_spec (arr : list Z) (key : Z) (res : bool) : Prop :=
  res = true <-> exists_in_list arr key.

Theorem contains_correct : forall (arr : list Z) (key : Z),
  contains_spec arr key (contains arr key).

Proof.
  Admitted.
