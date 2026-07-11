Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint myfun4_loop (x : list Z) (i : Z) (y : list Z) : list Z :=
  match x with
  | nil => y
  | cons hd tl =>
      if Z.eqb (Z.modulo hd 3) 0
      then myfun4_loop tl (i + 1) (y ++ (hd :: nil))
      else myfun4_loop tl (i + 1) y
  end.

Definition myfun4 (x : list Z) (y : list Z) : list Z :=
  myfun4_loop x 0 y.

Definition filter_div3 (x : list Z) : list Z :=
  filter (fun k => Z.eqb (Z.modulo k 3) 0) x.

Definition myfun4_spec (x y res : list Z) : Prop :=
  y = nil -> res = filter_div3 x.

Theorem myfun4_correct : forall (x y : list Z), myfun4_spec x y (myfun4 x y).

Proof.
  Admitted.
