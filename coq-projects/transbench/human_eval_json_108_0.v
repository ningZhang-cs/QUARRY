Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.
Open Scope list_scope.

Fixpoint has_common_element_aux2 (x : Z) (l2 : list Z) : bool :=
  match l2 with
  | nil => false
  | y :: ys => if (x =? y) then true else has_common_element_aux2 x ys
  end.

Fixpoint has_common_element_aux1 (l1 l2 : list Z) : bool :=
  match l1 with
  | nil => false
  | x :: xs =>
      if has_common_element_aux2 x l2
      then true
      else has_common_element_aux1 xs l2
  end.

Definition has_common_element (list1 list2 : list Z) : bool :=
  has_common_element_aux1 list1 list2.

Definition exists_common_element (list1 list2 : list Z) : Prop :=
  exists (i j : nat),
    (i < length list1)%nat /\
    (j < length list2)%nat /\
    nth i list1 0%Z = nth j list2 0%Z.

Definition has_common_element_spec (list1 list2 : list Z) (res : bool) : Prop :=
  res = true <-> exists_common_element list1 list2.

Theorem has_common_element_correct :
  forall (list1 list2 : list Z),
    has_common_element_spec list1 list2 (has_common_element list1 list2).
Proof.
  Admitted.
