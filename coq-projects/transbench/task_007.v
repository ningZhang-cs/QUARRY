From Coq Require Import ZArith List Bool Lia.
Import ListNotations.
Open Scope Z_scope.

Fixpoint sum_negatives_loop (arr : list Z) (acc : Z) : Z :=
  match arr with
  | [] => acc
  | h :: t =>
      sum_negatives_loop t (if h <? 0 then acc + h else acc)
  end.

Definition sum_negatives (arr : list Z) : Z :=
  sum_negatives_loop arr 0.

Fixpoint sum_negatives_ref (arr : list Z) : Z :=
  match arr with
  | [] => 0
  | h :: t => (if h <? 0 then h else 0) + sum_negatives_ref t
  end.

Definition sum_negatives_spec (arr : list Z) (res : Z) : Prop :=
  res = sum_negatives_ref arr.

Theorem sum_negatives_correct : forall arr : list Z,
  sum_negatives_spec arr (sum_negatives arr).
Proof.
  Admitted.
