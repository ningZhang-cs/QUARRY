Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint contains (l: list Z) (x: Z) : bool :=
  match l with
  | nil => false
  | h :: t => if Z.eqb h x then true else contains t x
  end.

Fixpoint difference_loop1 (arr1: list Z) (arr2: list Z) (result: list Z) : list Z :=
  match arr1 with
  | nil => result
  | h :: t =>
      if negb (contains arr2 h) && negb (contains result h) then
        difference_loop1 t arr2 (h :: result)
      else
        difference_loop1 t arr2 result
  end.

Fixpoint difference_loop2 (arr2: list Z) (arr1: list Z) (result: list Z) : list Z :=
  match arr2 with
  | nil => result
  | h :: t =>
      if negb (contains arr1 h) && negb (contains result h) then
        difference_loop2 t arr1 (h :: result)
      else
        difference_loop2 t arr1 result
  end.

Definition difference (arr1: list Z) (arr2: list Z) : list Z :=
  let partial_result := difference_loop1 arr1 arr2 nil in
  difference_loop2 arr2 arr1 partial_result.

Definition difference_spec (arr1 arr2 res : list Z) : Prop :=
  (forall (i : nat), 
    (i < length arr1)%nat -> 
    ~(exists (j : nat), (j < length arr2)%nat /\ nth j arr2 0%Z = nth i arr1 0%Z) ->
    exists (k : nat), (k < length res)%nat /\ nth k res 0%Z = nth i arr1 0%Z)
  /\
  (forall (i : nat),
    (i < length arr2)%nat -> 
    ~(exists (j : nat), (j < length arr1)%nat /\ nth j arr1 0%Z = nth i arr2 0%Z) ->
    exists (k : nat), (k < length res)%nat /\ nth k res 0%Z = nth i arr2 0%Z)
  /\
  (forall (i j : nat),
    (i < length res)%nat -> 
    (j < length res)%nat -> 
    i <> j -> 
    nth i res 0%Z <> nth j res 0%Z).

Theorem difference_correct : forall (arr1 arr2 : list Z), difference_spec arr1 arr2 (difference arr1 arr2).

Proof.
  Admitted.
