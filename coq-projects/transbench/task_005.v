From Coq Require Import ZArith List Bool Lia.
Import ListNotations.
Open Scope Z_scope.

Fixpoint count_frequency_aux
  (arr : list Z) (key : Z) (counter : nat) : nat :=
  match arr with
  | [] => counter
  | h :: t =>
      count_frequency_aux t key
        (if Z.eqb h key then S counter else counter)
  end.

Definition count_frequency (arr : list Z) (key : Z) : nat :=
  count_frequency_aux arr key 0.

Fixpoint count_frequency_ref (arr : list Z) (key : Z) : nat :=
  match arr with
  | [] => 0
  | h :: t =>
      (if Z.eqb h key then 1 else 0) + count_frequency_ref t key
  end.

Definition count_frequency_spec
  (arr : list Z) (key : Z) (res : nat) : Prop :=
  res = count_frequency_ref arr key.

Theorem count_frequency_correct : forall (arr : list Z) (key : Z),
  count_frequency_spec arr key (count_frequency arr key).
Proof.
  Admitted.
