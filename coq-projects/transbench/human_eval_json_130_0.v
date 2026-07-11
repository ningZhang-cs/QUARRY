Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint find_max_aux (l : list Z) (current_max : Z) : Z :=
  match l with
  | nil => current_max
  | h :: t =>
      if Z.gtb h current_max
      then find_max_aux t h
      else find_max_aux t current_max
  end.

Definition myfun1 (x : list Z) : Z :=
  match x with
  | nil => 0
  | h :: t => find_max_aux t h
  end.

Definition myfun1_spec (x : list Z) (res : Z) : Prop :=
  (length x >= 1)%nat /\
  (forall (i : nat), (i < length x)%nat -> res >= nth i x 0) /\
  (exists (i : nat), (i < length x)%nat /\ res = nth i x 0).

Theorem myfun1_correct : forall (x : list Z), (length x >= 1)%nat -> myfun1_spec x (myfun1 x).

Proof.
  Admitted.
