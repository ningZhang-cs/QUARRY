Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint find_max_loop (nums : list Z) (i : nat) (current_max : Z) : Z :=
  match nums with
  | nil => current_max
  | h :: t =>
      match i with
      | O => current_max
      | S i' =>
          let new_max := if Z.gtb h current_max then h else current_max in
          find_max_loop t i' new_max
      end
  end.

Definition find_max (nums : list Z) : Z :=
  match nums with
  | nil => 0
  | h :: t => find_max_loop t (length t) h
  end.

Definition find_max_spec (nums : list Z) (res : Z) : Prop :=
  (nums <> nil) /\
  (forall (i : nat), (Z.of_nat i) < Z.of_nat (length nums) ->
   (nth i nums 0%Z) <= res) /\
  (exists (i : nat), (Z.of_nat i) < Z.of_nat (length nums) /\
   (nth i nums 0%Z) = res).

Theorem find_max_correct : forall (nums : list Z),
  nums <> nil -> find_max_spec nums (find_max nums).

Proof.
  Admitted.
