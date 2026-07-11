Require Import ZArith.
Require Import List.
Require Import Bool.
Import ListNotations.

Open Scope Z_scope.

Fixpoint set_nth {A: Type} (l: list A) (n: nat) (v: A) : list A :=
  match l, n with
  | [], _ => []
  | _ :: xs, O => v :: xs
  | x :: xs, S n' => x :: set_nth xs n' v
  end.

Fixpoint nth_default {A: Type} (d: A) (l: list A) (n: nat) : A :=
  match l, n with
  | [], _ => d
  | x :: _, O => x
  | _ :: xs, S n' => nth_default d xs n'
  end.

Fixpoint init_loop (a: list Z) (i: nat) (N: nat) : list Z :=
  match i with
  | O => a
  | S i' =>
      if Nat.ltb i' N then
        init_loop (set_nth a i' 4) i' N
      else
        a
  end.

Fixpoint process_loop (a sum: list Z) (i: nat) (N: nat) : list Z :=
  match i with
  | O => sum
  | S i' =>
      if Nat.ltb i' N then
        let current_sum := nth_default 0 sum 0 in
        let current_val := nth_default 0 a i' in
        let new_sum :=
          if Z.eqb current_val 4 then
            current_sum + current_val
          else
            current_sum * current_val
        in
        process_loop a (set_nth sum 0 new_sum) i' N
      else
        sum
  end.

Definition myfun (a: list Z) (sum: list Z) (N: Z) : (list Z * list Z) :=
  let N_nat := Z.to_nat N in
  let sum' := set_nth sum 0 0 in
  let a' := init_loop a (N_nat + 1) N_nat in
  let sum'' := process_loop a' sum' (N_nat + 1) N_nat in
  (a', sum'').

Definition myfun_spec (a : list Z) (sum : list Z) (N : Z) (res : list Z * list Z) : Prop :=
  let (a', sum'') := res in
  (N > 0) /\
  (Z.of_nat (length a) = N) /\
  (Z.of_nat (length sum) = 1) /\
  (N < 1000) /\
  (nth_default 0 sum'' 0 = 4 * N).

Theorem myfun_correct : forall (a : list Z) (sum : list Z) (N : Z),
  N > 0 ->
  Z.of_nat (length a) = N ->
  Z.of_nat (length sum) = 1 ->
  N < 1000 ->
  myfun_spec a sum N (myfun a sum N).

Proof.
  Admitted.
