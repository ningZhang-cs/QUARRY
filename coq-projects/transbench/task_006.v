From Coq Require Import ZArith List Bool.
Import ListNotations.
Open Scope Z_scope.

Fixpoint count_frequency (arr : list Z) (target : Z) : nat :=
  match arr with
  | [] => 0
  | h :: t =>
      (if Z.eqb h target then 1 else 0) + count_frequency t target
  end.

Fixpoint remove_duplicates_loop
  (original remaining : list Z) : list Z :=
  match remaining with
  | [] => []
  | h :: t =>
      if Nat.eqb (count_frequency original h) 1
      then h :: remove_duplicates_loop original t
      else remove_duplicates_loop original t
  end.

Definition remove_duplicates (arr : list Z) : list Z :=
  remove_duplicates_loop arr arr.

Definition remove_duplicates_spec (arr res : list Z) : Prop :=
  res = filter (fun x => Nat.eqb (count_frequency arr x) 1) arr.

Theorem remove_duplicates_correct : forall arr : list Z,
  remove_duplicates_spec arr (remove_duplicates arr).
Proof.
  Admitted.
