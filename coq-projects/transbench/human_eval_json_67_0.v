Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint element_wise_subtract_loop (arr1 arr2 output : list Z) (index : nat) : list Z :=
  match index with
  | O => output
  | S n =>
      match arr1, arr2 with
      | h1::t1, h2::t2 => element_wise_subtract_loop t1 t2 (output ++ (h1 - h2 :: nil)) n
      | _, _ => output
      end
  end.

Definition element_wise_subtract (arr1 arr2 : list Z) : list Z :=
  element_wise_subtract_loop arr1 arr2 nil (length arr1).

Require Import Coq.ZArith.ZArith.
Require Import Coq.Lists.List.
Require Import Coq.Bool.Bool.
Import ListNotations.

Definition element_wise_subtract_spec (arr1 arr2 res : list Z) : Prop :=
  length arr1 = length arr2 /\
  (forall (i : nat), 
      Z.of_nat i < Z.of_nat (length arr1) -> 
      Z.le (Z.opp (Z.pow 2 31)) (nth i arr1 0 - nth i arr2 0) /\
      Z.le (nth i arr1 0 - nth i arr2 0) (Z.pow 2 31 - 1)) /\
  length res = length arr1 /\
  (forall (i : nat), 
      Z.of_nat i < Z.of_nat (length res) -> 
      nth i res 0 = nth i arr1 0 - nth i arr2 0).

Theorem element_wise_subtract_correct :
  forall (arr1 arr2 : list Z),
    length arr1 = length arr2 /\
    (forall (i : nat), 
        Z.of_nat i < Z.of_nat (length arr1) -> 
        Z.le (Z.opp (Z.pow 2 31)) (nth i arr1 0 - nth i arr2 0) /\
        Z.le (nth i arr1 0 - nth i arr2 0) (Z.pow 2 31 - 1))
    ->
    element_wise_subtract_spec arr1 arr2 (element_wise_subtract arr1 arr2).

Proof.
  Admitted.
