Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Arith.

Open Scope Z_scope.
Open Scope list_scope.

Fixpoint concat_aux (a b : list Z) (n : nat) (len : nat) : list Z :=
  match n with
  | O => nil
  | S n' =>
      let current_val :=
        if (n' <? length a)%nat then
          nth n' a 0
        else
          nth (n' - length a) b 0
      in
      current_val :: concat_aux a b n' len
  end.

Definition concat (a b : list Z) : list Z :=
  let len := (length a + length b)%nat in
  rev (concat_aux a b len len).

Definition concat_pre (a b : list Z) : Prop :=
  (length a <= 100)%nat /\ (length b <= 100)%nat.

Definition concat_post (a b : list Z) (c : list Z) : Prop :=
  (length c = length a + length b)%nat /\
  (forall (i : nat), (i < length a)%nat -> nth i c 0 = nth i a 0) /\
  (forall (i : nat), (length a <= i)%nat -> (i < length c)%nat -> nth i c 0 = nth (i - length a) b 0).

Definition concat_spec (a b res : list Z) : Prop :=
  concat_pre a b -> concat_post a b res.

Theorem concat_correct : forall (a b : list Z), concat_spec a b (concat a b).

Proof.
  Admitted.
