From Coq Require Import List.
From Coq Require Import ZArith.
Import ListNotations.
Open Scope Z_scope.

Fixpoint find_odd_numbers_aux (arr : list Z) (index : nat) : list Z :=
  match index with
  | O => []
  | S idx' =>
      match arr with
      | [] => []
      | hd :: tl =>
          let rest := find_odd_numbers_aux tl idx' in
          if Z.odd hd then hd :: rest else rest
      end
  end.

Definition find_odd_numbers (arr : list Z) : list Z :=
  find_odd_numbers_aux arr (length arr).

Definition is_odd (x : Z) : bool := Z.odd x.

Definition filter_odd (arr : list Z) : list Z :=
  filter is_odd arr.

Definition find_odd_numbers_spec (arr : list Z) (res : list Z) : Prop :=
  res = filter_odd arr.

Theorem find_odd_numbers_correct : forall (arr : list Z),
  find_odd_numbers_spec arr (find_odd_numbers arr).

Proof.
  Admitted.
