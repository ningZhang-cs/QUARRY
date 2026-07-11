Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint contains_aux (l : list Z) (key : Z) : bool :=
  match l with
  | nil => false
  | h :: t => if Z.eqb h key then true else contains_aux t key
  end.

Definition contains (str : list Z) (key : Z) : bool :=
  contains_aux str key.

Definition index_exists_prop (str : list Z) (key : Z) : Prop :=
  exists (i : nat), Z.of_nat i < Z.of_nat (length str) /\ nth i str 0%Z = key.

Definition contains_spec (str : list Z) (key : Z) (res : bool) : Prop :=
  res = true <-> index_exists_prop str key.

Theorem contains_correct : forall (str : list Z) (key : Z),
  contains_spec str key (contains str key).
Proof.
  Admitted.
