Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint myfun2_loop (x : list Z) (i : nat) : list Z :=
  match x with
  | nil => nil
  | hd :: tl =>
      if Nat.leb (S i) (length x) then
        (hd + 4) :: myfun2_loop tl i
      else
        hd :: tl
  end.

Definition myfun2 (x : list Z) : list Z :=
  myfun2_loop x 0.

Definition list_all_bounded (xs : list Z) (bound : Z) : Prop :=
  forall (i : nat), (i < length xs)%nat -> nth i xs 0%Z <= bound.

Definition myfun2_spec (x : list Z) (res : list Z) : Prop :=
  length res = length x /\
  forall (i : nat), (i < length x)%nat -> 
    nth i res 0%Z = nth i x 0%Z + 4%Z.

Theorem myfun2_correct : forall (x : list Z),
  list_all_bounded x 2147483643 -> myfun2_spec x (myfun2 x).

Proof.
  Admitted.
