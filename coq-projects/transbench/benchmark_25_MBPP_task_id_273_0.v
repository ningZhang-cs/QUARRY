Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint element_wise_subtract_aux (arr1 arr2 : list Z) (index : nat) : list Z :=
  match index with
  | O => nil
  | S n =>
      match nth_error arr1 n, nth_error arr2 n with
      | Some x, Some y => element_wise_subtract_aux arr1 arr2 n ++ (x - y :: nil)
      | _, _ => element_wise_subtract_aux arr1 arr2 n
      end
  end.

Definition element_wise_subtract (arr1 arr2 : list Z) : list Z :=
  element_wise_subtract_aux arr1 arr2 (length arr1).

Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Lia.

Open Scope Z_scope.

Definition element_wise_subtract_spec (arr1 arr2 res : list Z) : Prop :=
  length arr1 = length arr2 /\
  (forall (i : nat),
    (i < length arr1)%nat ->
    Z.le (Z.opp (Z.pow 2 31)) (nth i arr1 0 - nth i arr2 0) /\
    Z.le (nth i arr1 0 - nth i arr2 0) (Z.pow 2 31 - 1)) /\
  length res = length arr1 /\
  (forall (i : nat),
    (i < length res)%nat ->
    nth i res 0 = nth i arr1 0 - nth i arr2 0).

Theorem element_wise_subtract_correct :
  forall (arr1 arr2 : list Z),
    length arr1 = length arr2 /\
    (forall (i : nat),
      (i < length arr1)%nat ->
      Z.le (Z.opp (Z.pow 2 31)) (nth i arr1 0 - nth i arr2 0) /\
      Z.le (nth i arr1 0 - nth i arr2 0) (Z.pow 2 31 - 1)) ->
    element_wise_subtract_spec arr1 arr2 (element_wise_subtract arr1 arr2).

Proof.
  Admitted.
