Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint choose_odd_aux (v : list Z) (j : nat) : option nat :=
  match v with
  | nil => None
  | hd :: tl =>
      if Z.odd hd then Some j
      else choose_odd_aux tl (S j)
  end.

Definition choose_odd (v : list Z) : option nat :=
  choose_odd_aux v 0.

Definition list_nth_Z {A : Type} (l : list A) (i : Z) (default : A) : A :=
  match Z.to_nat i with
  | n => nth n l default
  end.

Definition choose_odd_spec (v : list Z) (res : option nat) : Prop :=
  (exists (q : nat), (Z.of_nat q) < Z.of_nat (length v) /\ Z.odd (nth q v 0%Z) = true) ->
  match res with
  | Some idx => (idx < length v)%nat
  | None => False
  end.

Theorem choose_odd_correct : forall (v : list Z), choose_odd_spec v (choose_odd v).

Proof.
  Admitted.
