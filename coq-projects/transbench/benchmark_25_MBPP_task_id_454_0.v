Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint contains_z_aux (text : list Z) (index : Z) : bool :=
  match text with
  | nil => false
  | cons h t =>
      if Z.eqb h 90 || Z.eqb h 122
      then true
      else contains_z_aux t (index + 1)
  end.

Definition contains_z (text : list Z) : bool :=
  contains_z_aux text 0.

Definition contains_z_spec (text : list Z) (res : bool) : Prop :=
  res = true <-> (exists (i : nat), (i < length text)%nat /\ 
           (nth i text 0 = 90 \/ nth i text 0 = 122)).

Theorem contains_z_correct : forall (text : list Z), contains_z_spec text (contains_z text).

Proof.
  Admitted.
