Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint filter_odd_loop (arr : list Z) (index : Z) (odd_list : list Z) : list Z :=
  match arr with
  | nil => odd_list
  | cons hd tl =>
      if Z.eqb (Z.modulo hd 2) 0
      then filter_odd_loop tl (index + 1) odd_list
      else filter_odd_loop tl (index + 1) (odd_list ++ hd :: nil)
  end.

Definition filter_odd_numbers (arr : list Z) : list Z :=
  filter_odd_loop arr 0 nil.

Definition is_odd (x : Z) : bool := negb (Z.eqb (Z.modulo x 2) 0).

Definition filter_odd_numbers_spec (arr : list Z) (res : list Z) : Prop :=
  res = filter is_odd arr.

Theorem filter_odd_numbers_correct : forall (arr : list Z),
  filter_odd_numbers_spec arr (filter_odd_numbers arr).

Proof.
  Admitted.
