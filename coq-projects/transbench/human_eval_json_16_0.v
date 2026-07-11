Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint process_a_loop (i : Z) (N : Z) (a : list Z) : list Z :=
  match a with
  | nil => nil
  | hd :: tl =>
    if Z.ltb i N then
      let new_val := if Z.even i then 2 else 0 in
      new_val :: process_a_loop (i + 1) N tl
    else
      a
  end.

Fixpoint process_sum_loop (i : Z) (N : Z) (a : list Z) (sum_acc : Z) : Z :=
  match a with
  | nil => sum_acc
  | hd :: tl =>
    if Z.ltb i N then
      let new_sum := if Z.eqb i 0 then 0 else sum_acc + hd in
      process_sum_loop (i + 1) N tl new_sum
    else
      sum_acc
  end.

Definition myfun (a : list Z) (sum : list Z) (N : Z) : (list Z * list Z) :=
  let processed_a := process_a_loop 0 N a in
  let final_sum := process_sum_loop 0 N processed_a (hd 0 sum) in
  (processed_a, final_sum :: tl sum).

Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Lia.

Open Scope Z_scope.

Definition length_Z {A : Type} (l : list A) : Z :=
  Z.of_nat (length l).

Definition list_nth_Z {A : Type} (l : list A) (i : Z) (default : A) : A :=
  if (0 <=? i) && (i <? length_Z l) then
    nth (Z.to_nat i) l default
  else
    default.

Definition myfun_pre (a : list Z) (sum : list Z) (N : Z) : Prop :=
  (length_Z a = N) /\
  (length_Z sum = 1) /\
  (N > 0) /\
  (N < 1000).

Definition myfun_post (a : list Z) (sum : list Z) (N : Z) (res : list Z * list Z) : Prop :=
  let (processed_a, result_sum) := res in
  let final_sum_val := list_nth_Z result_sum 0 0 in
  (final_sum_val <= 2 * N).

Definition myfun_spec (a : list Z) (sum : list Z) (N : Z) (res : list Z * list Z) : Prop :=
  myfun_pre a sum N -> myfun_post a sum N res.

Theorem myfun_correct : forall (a : list Z) (sum : list Z) (N : Z),
  myfun_pre a sum N -> myfun_spec a sum N (myfun a sum N).

Proof.
  Admitted.
