From Coq Require Import List ZArith.
Import ListNotations.
Open Scope Z_scope.

Fixpoint linear_search_aux (a : list Z) (e : Z) (n : nat) : option nat :=
  match a with
  | [] => None
  | h :: t =>
      if Z.eqb h e
      then Some n
      else linear_search_aux t e (S n)
  end.

Definition linear_search (a : list Z) (e : Z) : option nat :=
  linear_search_aux a e 0.

Definition linear_search_spec (a : list Z) (e : Z) (res : option nat) : Prop :=
  (exists i : nat, (i < length a)%nat /\ nth i a 0%Z = e) ->
  match res with
  | Some n =>
      (n < length a)%nat /\
      nth n a 0%Z = e /\
      (forall k : nat, (k < n)%nat -> nth k a 0%Z <> e)
  | None => False
  end.

Theorem linear_search_correct : forall (a : list Z) (e : Z),
  linear_search_spec a e (linear_search a e).

Proof.
  Admitted.
