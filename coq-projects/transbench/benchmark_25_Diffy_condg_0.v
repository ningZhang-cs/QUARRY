Require Import ZArith.
Require Import List.
Require Import Bool.
Import ListNotations.

Open Scope Z_scope.

Fixpoint set_nth {A : Type} (l : list A) (n : nat) (v : A) : list A :=
  match l, n with
  | [], _ => []
  | _ :: xs, O => v :: xs
  | x :: xs, S n' => x :: set_nth xs n' v
  end.

Fixpoint init_loop (i : nat) (N : nat) (a : list Z) : list Z :=
  match i with
  | O => a
  | S i' =>
      if Nat.ltb i' N then
        init_loop i' N (set_nth a i' 1%Z)
      else
        a
  end.

Fixpoint sum_loop (i : nat) (N : nat) (a : list Z) (acc : Z) : Z :=
  match i with
  | O => acc
  | S i' =>
      if Nat.ltb i' N then
        match nth_error a i' with
        | Some val => sum_loop i' N a (acc + val)
        | None => sum_loop i' N a acc
        end
      else
        acc
  end.

Fixpoint update_loop (i : nat) (N : nat) (total_sum : Z) (a : list Z) : list Z :=
  match i with
  | O => a
  | S i' =>
      if Nat.ltb i' N then
        match nth_error a i' with
        | Some val =>
            let new_val := if Z.eqb total_sum (Z.of_nat N) then val - 1 else val + 1 in
            update_loop i' N total_sum (set_nth a i' new_val)
        | None => update_loop i' N total_sum a
        end
      else
        a
  end.

Definition myfun (a : list Z) (sum : list Z) (N : Z) : (list Z * list Z) :=
  let N_nat := Z.to_nat N in
  let sum' := set_nth sum 0 0%Z in
  let a' := init_loop (S N_nat) N_nat a in
  let total_sum := sum_loop (S N_nat) N_nat a' 0%Z in
  let sum'' := set_nth sum' 0 total_sum in
  let a'' := update_loop (S N_nat) N_nat total_sum a' in
  (a'', sum'').

Definition requires_myfun (a : list Z) (sum : list Z) (N : Z) : Prop :=
  (N > 0)%Z /\
  (Z.of_nat (length a) = N) /\
  (Z.of_nat (length sum) = 1)%Z.

Definition ensures_myfun (a : list Z) (sum : list Z) (N : Z) (res : list Z * list Z) : Prop :=
  let (a_res, sum_res) := res in
  forall (k : nat), (Z.of_nat k < N)%Z -> nth k a_res 0%Z = 0%Z.

Definition myfun_spec (a : list Z) (sum : list Z) (N : Z) (res : list Z * list Z) : Prop :=
  requires_myfun a sum N -> ensures_myfun a sum N res.

Theorem myfun_correct : forall (a : list Z) (sum : list Z) (N : Z),
  requires_myfun a sum N -> myfun_spec a sum N (myfun a sum N).

Proof.
  Admitted.
