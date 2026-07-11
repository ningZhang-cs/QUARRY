From Coq Require Import ZArith List Lia.
Import ListNotations.
Open Scope Z_scope.

Fixpoint element_wise_modulo (arr1 arr2 : list Z) : list Z :=
  match arr1, arr2 with
  | x :: xs, y :: ys => Z.modulo x y :: element_wise_modulo xs ys
  | _, _ => []
  end.

Definition element_wise_modulo_pre (arr1 arr2 : list Z) : Prop :=
  length arr1 = length arr2 /\
  forall i : nat, (i < length arr2)%nat -> nth i arr2 0 <> 0.

Definition element_wise_modulo_spec
  (arr1 arr2 res : list Z) : Prop :=
  length res = length arr1 /\
  forall i : nat, (i < length arr1)%nat ->
    nth i res 0 = Z.modulo (nth i arr1 0) (nth i arr2 0).

Theorem element_wise_modulo_correct : forall (arr1 arr2 : list Z),
  element_wise_modulo_pre arr1 arr2 ->
  element_wise_modulo_spec arr1 arr2 (element_wise_modulo arr1 arr2).
Proof.
  Admitted.
