Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.
Open Scope list_scope.

Fixpoint contains (l : list Z) (x : Z) : bool :=
  match l with
  | nil => false
  | h :: t => if Z.eqb h x then true else contains t x
  end.

Fixpoint shared_elements_loop (list1 list2 shared : list Z) : list Z :=
  match list1 with
  | nil => shared
  | h :: t =>
      if contains list2 h && negb (contains shared h)
      then shared_elements_loop t list2 (h :: shared)
      else shared_elements_loop t list2 shared
  end.

Definition shared_elements (list1 list2 : list Z) : list Z :=
  shared_elements_loop list1 list2 nil.

Definition list_contains (l : list Z) (x : Z) : Prop :=
  exists (i : nat), (i < length l)%nat /\ nth i l 0%Z = x.

Definition no_duplicates (l : list Z) : Prop :=
  forall (i j : nat),
    (i < length l)%nat ->
    (j < length l)%nat ->
    nth i l 0%Z = nth j l 0%Z -> i = j.

Definition shared_elements_spec (list1 list2 : list Z) (res : list Z) : Prop :=
  (forall (x : Z), In x res -> In x list1 /\ In x list2) /\
  (forall (i j : nat),
      (i < length res)%nat ->
      (j < length res)%nat ->
      nth i res 0%Z = nth j res 0%Z -> i = j).

Theorem shared_elements_correct : forall (list1 list2 : list Z),
    shared_elements_spec list1 list2 (shared_elements list1 list2).

Proof.
  Admitted.
