Require Import ZArith.
Require Import List.
Require Import Bool.
Import ListNotations.

Fixpoint process_list_loop (a : list Z) (i : Z) (N : Z) : list Z :=
  match a with
  | [] => []
  | x :: xs =>
      if Z.ltb i N then
        let new_x := if Z.gtb x 2 then 2%Z else x in
        new_x :: process_list_loop xs (Z.add i 1) N
      else
        a
  end.

Fixpoint sum_list_loop (a : list Z) (i : Z) (N : Z) (acc : Z) : Z :=
  match a with
  | [] => acc
  | x :: xs =>
      if Z.ltb i N then
        sum_list_loop xs (Z.add i 1) N (Z.add acc x)
      else
        acc
  end.

Definition myfun (a : list Z) (N : Z) : Z :=
  let processed := process_list_loop a 0%Z N in
  sum_list_loop processed 0%Z N 0%Z.

Require Import ZArith.
Require Import List.
Require Import Bool.
Import ListNotations.

Definition len_equals_N (a : list Z) (N : Z) : Prop :=
  Z.of_nat (length a) = N.

Definition N_in_bounds (N : Z) : Prop :=
  (0 <= N <= 0x7FFF_FFFF)%Z.

Definition sum_le_2N (sum N : Z) : Prop :=
  (sum <= 2 * N)%Z.

Definition myfun_spec (a : list Z) (N : Z) (res : Z) : Prop :=
  len_equals_N a N /\ N_in_bounds N -> sum_le_2N res N.

Theorem myfun_correct : forall (a : list Z) (N : Z),
  myfun_spec a N (myfun a N).

Proof.
  Admitted.
