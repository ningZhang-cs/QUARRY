Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint linear_search_loop (nums : list Z) (target : Z) (i : Z) : Z :=
  match nums with
  | nil => -1
  | h :: t =>
      if Z.eqb h target
      then i
      else linear_search_loop t target (i + 1)
  end.

Definition linear_search (nums : list Z) (target : Z) : Z :=
  linear_search_loop nums target 0.

Definition linear_search_spec (nums : list Z) (target : Z) (res : Z) : Prop :=
  Z.of_nat (length nums) < 2147483648 /\
  (res < Z.of_nat (length nums) /\
  (res >= 0 -> nth (Z.to_nat res) nums 0 = target) /\
  (res >= 0 -> forall (i : nat), 
      Z.of_nat i < res -> nth i nums 0 <> target) /\
  (res < 0 -> forall (i : nat), 
      (i < length nums)%nat -> nth i nums 0 <> target)).

Theorem linear_search_correct : forall (nums : list Z) (target : Z),
    Z.of_nat (length nums) < 2147483648 ->
    linear_search_spec nums target (linear_search nums target).

Proof.
  Admitted.
