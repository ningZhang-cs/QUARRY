Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.
Open Scope list_scope.

Fixpoint find_negative_loop (arr : list Z) (index : nat) : list Z :=
  match arr with
  | nil => nil
  | h :: t =>
    if (h <? 0)%Z
    then h :: find_negative_loop t (S index)
    else find_negative_loop t (S index)
  end.

Definition find_negative_numbers (arr : list Z) : list Z :=
  find_negative_loop arr 0.

Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.
Open Scope list_scope.

Definition filter_negative (arr : list Z) : list Z :=
  filter (fun x => (x <? 0)%Z) arr.

Definition find_negative_numbers_spec (arr res : list Z) : Prop :=
  res = filter_negative arr.

Theorem find_negative_numbers_correct : 
  forall (arr : list Z),
    find_negative_numbers_spec arr (find_negative_numbers arr).

Proof.
  Admitted.
