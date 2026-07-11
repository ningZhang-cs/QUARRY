Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Arith.
Import ListNotations.

Open Scope Z_scope.

Fixpoint set_nth {A} (l: list A) (n: nat) (v: A) : list A :=
  match l, n with
  | [], _ => []
  | x :: xs, O => v :: xs
  | x :: xs, S n' => x :: set_nth xs n' v
  end.

Fixpoint sum_loop (l: list Z) (acc: Z) : Z :=
  match l with
  | [] => acc
  | x :: xs => sum_loop xs (acc + x)
  end.

Definition sum (l: list Z) : Z := sum_loop l 0.

Fixpoint init_ones_loop (n: nat) : list Z :=
  match n with
  | O => []
  | S n' => 1 :: init_ones_loop n'
  end.

Fixpoint adjust_loop (a: list Z) (total: Z) (target: Z) (idx: nat) : list Z :=
  match a with
  | [] => []
  | x :: xs =>
    let new_val := if total =? target then x - 1 else x + 1 in
    new_val :: adjust_loop xs total target (S idx)
  end.

Definition myfun (a: list Z) (sum_val: list Z) (N: Z) : (list Z * list Z) :=
  let n_nat := Z.to_nat N in
  let sum_updated := set_nth sum_val 0 0 in
  let a_ones := init_ones_loop n_nat in
  let total_sum := sum a_ones in
  let sum_final := set_nth sum_updated 0 total_sum in
  let a_adjusted := adjust_loop a_ones total_sum N 0 in
  (a_adjusted, sum_final).

Definition requires_spec (a: list Z) (sum_val: list Z) (N: Z) : Prop :=
  N > 0 /\
  Z.of_nat (length a) = N /\
  length sum_val = 1%nat.

Definition ensures_spec (a: list Z) (sum_val: list Z) (N: Z) (res: list Z * list Z) : Prop :=
  let (a_adjusted, sum_final) := res in
  forall (k: nat), Z.of_nat k < N -> nth k a_adjusted 0 = 0.

Definition myfun_spec (a: list Z) (sum_val: list Z) (N: Z) (res: list Z * list Z) : Prop :=
  requires_spec a sum_val N -> ensures_spec a sum_val N res.

Theorem myfun_correct : forall (a: list Z) (sum_val: list Z) (N: Z),
  myfun_spec a sum_val N (myfun a sum_val N).

Proof.
  Admitted.
