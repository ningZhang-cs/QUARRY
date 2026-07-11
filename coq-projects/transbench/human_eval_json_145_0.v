Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint linear_search_loop (a : list Z) (e : Z) (n : nat) : option nat :=
  match a with
  | nil => None
  | h :: t =>
      if Z.eqb h e
      then Some n
      else linear_search_loop t e (S n)
  end.

Definition linear_search (a : list Z) (e : Z) : option nat :=
  linear_search_loop a e 0.

Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Lia.

Open Scope Z_scope.

Definition in_list (a : list Z) (e : Z) : Prop :=
  exists (i : nat), (Z.of_nat i) < Z.of_nat (length a) /\ nth i a 0%Z = e.

Definition linear_search_spec (a : list Z) (e : Z) (res : option nat) : Prop :=
  match res with
  | Some n => 
      (0 <= Z.of_nat n /\ (n < length a)%nat) /\
      nth n a 0%Z = e /\
      (forall (k : nat), 
          (Z.of_nat k) < Z.of_nat n -> 
          nth k a 0%Z <> e)
  | None => ~(in_list a e)
  end.

Theorem linear_search_correct : forall (a : list Z) (e : Z),
    in_list a e -> linear_search_spec a e (linear_search a e).

Proof.
  Admitted.
