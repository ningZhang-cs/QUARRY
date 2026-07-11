Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.
Open Scope list_scope.

Fixpoint is_smaller_loop (arr1 arr2 : list Z) (index : nat) : bool :=
  match arr1, arr2 with
  | h1::t1, h2::t2 =>
      if Z.leb h1 h2 then false
      else is_smaller_loop t1 t2 (S index)
  | _, _ => true
  end.

Definition is_smaller (arr1 arr2 : list Z) : bool :=
  is_smaller_loop arr1 arr2 0.

Definition is_smaller_spec (arr1 arr2 : list Z) (res : bool) : Prop :=
  (length arr1 = length arr2) ->
  (res = true <-> (forall (i : nat), (Z.of_nat i) < Z.of_nat (length arr1) -> nth i arr1 0 > nth i arr2 0)).

Theorem is_smaller_correct : forall (arr1 arr2 : list Z),
    length arr1 = length arr2 ->
    is_smaller_spec arr1 arr2 (is_smaller arr1 arr2).

Proof.
  Admitted.
