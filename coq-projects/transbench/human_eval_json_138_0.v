Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint contains (x : Z) (l : list Z) : bool :=
  match l with
  | nil => false
  | h :: t => if h =? x then true else contains x t
  end.

Fixpoint remove_duplicates_loop (nums res : list Z) : list Z :=
  match nums with
  | nil => res
  | h :: t =>
      if contains h res
      then remove_duplicates_loop t res
      else remove_duplicates_loop t (h :: res)
  end.

Definition remove_duplicates (nums : list Z) : list Z :=
  remove_duplicates_loop nums nil.

Require Import Coq.ZArith.ZArith.
Require Import Coq.Lists.List.
Require Import Coq.Bool.Bool.
Require Import Coq.Sets.Ensembles.
Require Import Coq.Sets.Finite_sets.

Definition list_to_set {A : Type} (l : list A) : Ensemble A :=
  fun x => List.In x l.

Fixpoint seq_to_set_rec (seq : list Z) : Ensemble Z :=
  match seq with
  | nil => Empty_set Z
  | h :: t => Add Z (seq_to_set_rec t) h
  end.

Definition no_duplicates (l : list Z) : Prop :=
  forall (i j : nat),
    (i < length l)%nat ->
    (j < length l)%nat ->
    nth i l 0%Z = nth j l 0%Z -> i = j.

Definition remove_duplicates_spec (nums : list Z) (res : list Z) : Prop :=
  no_duplicates res /\
  Included Z (list_to_set nums) (list_to_set res) /\
  Included Z (list_to_set res) (list_to_set nums).

Theorem remove_duplicates_correct :
  forall (nums : list Z), remove_duplicates_spec nums (remove_duplicates nums).
Proof.
  Admitted.
