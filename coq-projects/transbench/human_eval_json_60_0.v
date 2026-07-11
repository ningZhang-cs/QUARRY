Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.
Open Scope list_scope.

Fixpoint is_greater_loop (arr : list Z) (number : Z) (i : nat) : bool :=
  match arr with
  | nil => true
  | cons h t =>
      match i with
      | O => true
      | S i' =>
          if Z.leb number h
          then false
          else is_greater_loop t number i'
      end
  end.

Definition is_greater (arr : list Z) (number : Z) : bool :=
  is_greater_loop arr number (length arr).

Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Lia.

Open Scope Z_scope.
Open Scope list_scope.

Definition is_greater_spec (arr : list Z) (number : Z) (res : bool) : Prop :=
  res = true <-> (forall (i : nat), (i < length arr)%nat -> number > nth i arr 0%Z).

Theorem is_greater_correct : forall (arr : list Z) (number : Z),
    is_greater_spec arr number (is_greater arr number).

Proof.
  Admitted.
