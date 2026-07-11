From Coq Require Import List ZArith.
Import ListNotations.

Fixpoint concat_aux (a b : list Z) (n total : nat) : list Z :=
  match n with
  | O => []
  | S n' =>
      let idx := (total - n)%nat in
      let val :=
          if (idx <? length a)%nat then
            nth idx a 0%Z
          else
            nth (idx - length a) b 0%Z
      in
      val :: concat_aux a b n' total
  end.

Definition concat (a b : list Z) : list Z :=
  concat_aux a b (length a + length b) (length a + length b).

Definition concat_pre (a b : list Z) : Prop :=
  (length a <= 100)%nat /\ (length b <= 100)%nat.

Definition concat_post (a b : list Z) (res : list Z) : Prop :=
  (length res = length a + length b)%nat /\
  (forall (i : nat), (i < length a)%nat -> nth i res 0%Z = nth i a 0%Z) /\
  (forall (i : nat), (length a <= i)%nat -> (i < length res)%nat -> 
   nth i res 0%Z = nth (i - length a) b 0%Z).

Definition concat_spec (a b res : list Z) : Prop :=
  concat_pre a b -> concat_post a b res.

Theorem concat_correct : forall (a b : list Z), concat_spec a b (concat a b).

Proof.
  Admitted.
