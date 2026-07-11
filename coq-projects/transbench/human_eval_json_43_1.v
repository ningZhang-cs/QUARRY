Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint contains (l : list Z) (x : Z) : bool :=
  match l with
  | nil => false
  | h :: t => if h =? x then true else contains t x
  end.

Fixpoint remove_elements_loop (arr1 : list Z) (arr2 : list Z) (index : nat) : list Z :=
  match arr1 with
  | nil => nil
  | h :: t =>
      if contains arr2 h then
        remove_elements_loop t arr2 (S index)
      else
        h :: remove_elements_loop t arr2 (S index)
  end.

Definition remove_elements (arr1 : list Z) (arr2 : list Z) : list Z :=
  remove_elements_loop arr1 arr2 0.

Require Import ZArith.
Require Import List.
Require Import Bool.

Definition contains_spec (l : list Z) (x : Z) : Prop :=
  exists i : nat, (i < length l)%nat /\ nth i l 0%Z = x.

Definition remove_elements_spec (arr1 arr2 res : list Z) : Prop :=
  (forall (i : nat),
    (i < length res)%nat ->
    contains_spec arr1 (nth i res 0%Z) /\ ~ contains_spec arr2 (nth i res 0%Z)) /\
  (forall (i : nat),
    (i < length arr1)%nat ->
    contains_spec arr2 (nth i arr1 0%Z) \/ contains_spec res (nth i arr1 0%Z)).

Theorem remove_elements_correct :
  forall (arr1 arr2 : list Z),
    remove_elements_spec arr1 arr2 (remove_elements arr1 arr2).

Proof.
  Admitted.
