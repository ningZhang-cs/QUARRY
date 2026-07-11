Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.
Open Scope list_scope.

Fixpoint cube_element_loop (nums : list Z) (i : Z) (acc : list Z) : list Z :=
  match nums with
  | nil => rev acc
  | cons hd tl =>
      let cubed := hd * hd * hd in
      cube_element_loop tl (i + 1) (cubed :: acc)
  end.

Definition cube_element (nums : list Z) : list Z :=
  cube_element_loop nums 0 nil.

Definition i32_min : Z := -2147483648.
Definition i32_max : Z := 2147483647.

Definition cube_element_pre (nums : list Z) : Prop :=
  (forall (k : nat), 
    Z.of_nat k < Z.of_nat (length nums) ->
    i32_min <= (nth k nums 0) * (nth k nums 0) <= i32_max) /\
  (forall (k : nat),
    Z.of_nat k < Z.of_nat (length nums) ->
    i32_min <= (nth k nums 0) * (nth k nums 0) * (nth k nums 0) <= i32_max).

Definition cube_element_post (nums res : list Z) : Prop :=
  forall (i : nat),
    Z.of_nat i < Z.of_nat (length nums) ->
    nth i res 0 = (nth i nums 0) * (nth i nums 0) * (nth i nums 0).

Definition cube_element_spec (nums res : list Z) : Prop :=
  cube_element_pre nums -> cube_element_post nums res.

Theorem cube_element_correct : forall (nums : list Z),
  cube_element_pre nums -> cube_element_spec nums (cube_element nums).

Proof.
  Admitted.
