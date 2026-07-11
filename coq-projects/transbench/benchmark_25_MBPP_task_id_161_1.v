From Coq Require Import List.
From Coq Require Import ZArith.
From Coq Require Import Bool.
Import ListNotations.
Open Scope Z_scope.

Fixpoint contains (l : list Z) (x : Z) : bool :=
  match l with
  | [] => false
  | h :: t => if Z.eqb h x then true else contains t x
  end.

Fixpoint remove_elements_aux (arr1 arr2 : list Z) : list Z :=
  match arr1 with
  | [] => []
  | h :: t => if contains arr2 h
              then remove_elements_aux t arr2
              else h :: remove_elements_aux t arr2
  end.

Definition remove_elements (arr1 arr2 : list Z) : list Z :=
  remove_elements_aux arr1 arr2.

Definition contains_spec (l : list Z) (x : Z) : Prop :=
  In x l.

Definition remove_elements_spec (arr1 arr2 : list Z) (res : list Z) : Prop :=
  (forall (i : nat), (i < length res)%nat ->
    contains_spec arr1 (nth i res 0%Z) /\ ~ contains_spec arr2 (nth i res 0%Z)) /\
  (forall (i : nat), (i < length arr1)%nat ->
    contains_spec arr2 (nth i arr1 0%Z) \/ contains_spec res (nth i arr1 0%Z)).

Theorem remove_elements_correct : forall (arr1 arr2 : list Z),
  remove_elements_spec arr1 arr2 (remove_elements arr1 arr2).

Proof.
  Admitted.
