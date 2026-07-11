Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint process_a_loop (i : Z) (N : Z) (a : list Z) : list Z :=
  if Z_lt_ge_dec i N then
    let new_val := if Z.eqb (i mod 5) 0 then 5 else 0 in
    match a with
    | nil => nil
    | _ :: rest => new_val :: process_a_loop (i + 1) N rest
    end
  else a.

Fixpoint process_sum_loop (i : Z) (N : Z) (a sum : list Z) : list Z :=
  if Z_lt_ge_dec i N then
    match a, sum with
    | a_head :: a_tail, sum_head :: sum_tail =>
        let new_sum := if Z.eqb i 0 then 0 else sum_head + a_head in
        new_sum :: process_sum_loop (i + 1) N a_tail (new_sum :: sum_tail)
    | _, _ => sum
    end
  else sum.

Definition myfun (a : list Z) (sum : list Z) (N : Z) : (list Z * list Z) :=
  let processed_a := process_a_loop 0 N a in
  let processed_sum := process_sum_loop 0 N processed_a sum in
  (processed_a, processed_sum).

Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Lia.

Open Scope Z_scope.

Definition myfun_pre (a : list Z) (sum : list Z) (N : Z) : Prop :=
  Z.of_nat (length a) = N /\
  length sum = 1%nat /\
  N > 0 /\
  N < 1000.

Definition myfun_post (a : list Z) (sum : list Z) (N : Z) (res : list Z * list Z) : Prop :=
  let (processed_a, processed_sum) := res in
  match processed_sum with
  | s :: _ => s <= 5 * N
  | nil => False
  end.

Definition myfun_spec (a : list Z) (sum : list Z) (N : Z) (res : list Z * list Z) : Prop :=
  myfun_pre a sum N -> myfun_post a sum N res.

Theorem myfun_correct : forall (a : list Z) (sum : list Z) (N : Z),
  myfun_pre a sum N -> myfun_spec a sum N (myfun a sum N).

Proof.
  Admitted.
