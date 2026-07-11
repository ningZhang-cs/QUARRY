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

Fixpoint first_loop (a : list Z) (i : nat) (N : nat) : list Z :=
  match i with
  | O => a
  | S i' =>
      if Nat.ltb i' N then
        let new_a := if Nat.eqb (i' mod 4) 0 then set_nth a i' 4 else set_nth a i' 0 in
        first_loop new_a i' N
      else
        a
  end.

Fixpoint second_loop (a sum : list Z) (i : nat) (N : nat) : list Z :=
  match i with
  | O => sum
  | S i' =>
      if Nat.ltb i' N then
        match sum with
        | [] => second_loop a [0] i' N
        | s0 :: rest =>
            let new_sum := if Nat.eqb i' 0 then [0] else [s0 + nth i' a 0] in
            second_loop a new_sum i' N
        end
      else
        sum
  end.

Definition myfun (a : list Z) (sum : list Z) (N : Z) : (list Z * list Z) :=
  let N_nat := Z.to_nat N in
  let new_a := first_loop a N_nat N_nat in
  let new_sum := second_loop new_a sum N_nat N_nat in
  (new_a, new_sum).

Definition list_len_eq {A : Type} (l : list A) (n : Z) : Prop :=
  Z.of_nat (length l) = n.

Definition myfun_spec (a : list Z) (sum : list Z) (N : Z) (res : list Z * list Z) : Prop :=
  let (new_a, new_sum) := res in
  list_len_eq a N /\
  list_len_eq sum 1 /\
  N > 0 /\
  N < 1000 /\
  match new_sum with
  | [] => False
  | s0 :: _ => s0 <= 4 * N
  end.

Theorem myfun_correct : forall (a : list Z) (sum : list Z) (N : Z),
  list_len_eq a N ->
  list_len_eq sum 1 ->
  N > 0 ->
  N < 1000 ->
  myfun_spec a sum N (myfun a sum N).

Proof.
  Admitted.
