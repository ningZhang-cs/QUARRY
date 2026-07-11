Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint square_nums_aux (nums : list Z) (acc : list Z) : list Z :=
  match nums with
  | nil => rev acc
  | h :: t => square_nums_aux t ((h * h) :: acc)
  end.

Definition square_nums (nums : list Z) : list Z :=
  square_nums_aux nums nil.

Definition square_nums_spec (nums : list Z) (res : list Z) : Prop :=
  (forall (k : nat),
      (k < length nums)%nat ->
      0 <= nth k nums 0 * nth k nums 0 < Z.pow 2 31) /\
  length nums = length res /\
  (forall (k : nat),
      (k < length nums)%nat ->
      nth k res 0 = nth k nums 0 * nth k nums 0).

Theorem square_nums_correct :
  forall (nums : list Z),
    (forall (k : nat),
        (k < length nums)%nat ->
        0 <= nth k nums 0 * nth k nums 0 < Z.pow 2 31) ->
    square_nums_spec nums (square_nums nums).
Proof.
  Admitted.
