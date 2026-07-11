Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Arith.
Import ListNotations.

Open Scope Z_scope.

Fixpoint set_nth {A : Type} (l : list A) (n : nat) (value : A) : list A :=
  match l, n with
  | [], _ => []
  | _ :: xs, O => value :: xs
  | x :: xs, S n' => x :: set_nth xs n' value
  end.

Fixpoint myfun_loop1 (i : nat) (N : nat) (a : list Z) : list Z :=
  match i with
  | O => a
  | S i' => 
      if leb i' N then
        let value := Z.of_nat (i' mod 5) in
        let a' := set_nth a i' value in
        myfun_loop1 i' N a'
      else
        a
  end.

Fixpoint myfun_loop2 (i : nat) (N : nat) (a sum : list Z) : list Z :=
  match i with
  | O => sum
  | S i' =>
      if leb i' N then
        match sum with
        | [] => sum
        | s0 :: rest =>
            if Nat.eqb i' 0 then
              let sum' := set_nth sum 0 0 in
              myfun_loop2 i' N a sum'
            else
              match nth_error a i' with
              | Some aval => 
                  let sum' := set_nth sum 0 (s0 + aval) in
                  myfun_loop2 i' N a sum'
              | None => sum
              end
        end
      else
        sum
  end.

Definition myfun (a : list Z) (sum : list Z) (N : Z) : (list Z * list Z) :=
  let N_nat := Z.to_nat N in
  let a' := myfun_loop1 N_nat N_nat a in
  let sum' := myfun_loop2 N_nat N_nat a' sum in
  (a', sum').

Require Import Coq.ZArith.ZArith.
Require Import Coq.Lists.List.
Require Import Coq.Bool.Bool.
Require Import Coq.Arith.Arith.
Require Import Coq.Arith.Compare_dec.

Open Scope Z_scope.

Definition list_len_eq_Z {A : Type} (l : list A) (n : Z) : Prop :=
  Z.of_nat (length l) = n.

Definition myfun_spec (a : list Z) (sum : list Z) (N : Z) (res : list Z * list Z) : Prop :=
  let (a', sum') := res in
  list_len_eq_Z a N /\
  list_len_eq_Z sum 1 /\
  N > 0 /\
  N < 1000 /\
  match sum' with
  | s0 :: _ => s0 <= 4 * N
  | _ => False
  end.

Theorem myfun_correct : forall (a : list Z) (sum : list Z) (N : Z),
  list_len_eq_Z a N ->
  list_len_eq_Z sum 1 ->
  N > 0 ->
  N < 1000 ->
  myfun_spec a sum N (myfun a sum N).

Proof.
  Admitted.
