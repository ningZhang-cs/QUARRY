From Coq Require Import ZArith.
From Coq Require Import List.
From Coq Require Import Bool.
From Coq Require Import Arith.

Import ListNotations.

Open Scope Z_scope.

Fixpoint set_loop (i : Z) (N : Z) (a : list Z) : list Z :=
  if Z.ltb i N then
    match a with
    | [] => []
    | _ :: a_tl => 
        let new_val := Z.modulo i 2 in
        new_val :: set_loop (i + 1) N a_tl
    end
  else a.

Fixpoint sum_loop (i : Z) (N : Z) (a : list Z) (sum_acc : Z) : Z :=
  if Z.ltb i N then
    match a with
    | [] => sum_acc
    | a_hd :: a_tl =>
        let new_sum := if Z.eqb i 0 then 0 else sum_acc + a_hd in
        sum_loop (i + 1) N a_tl new_sum
    end
  else sum_acc.

Definition myfun (a : list Z) (N : Z) : (list Z * Z) :=
  let updated_a := set_loop 0 N a in
  let final_sum := sum_loop 0 N updated_a 0 in
  (updated_a, final_sum).

Definition requires (a : list Z) (N : Z) : Prop :=
  Z.of_nat (length a) = N /\ N > 0.

Definition ensures (a : list Z) (N : Z) (res : list Z * Z) : Prop :=
  let (updated_a, final_sum) := res in
  final_sum <= N.

Definition myfun_spec (a : list Z) (N : Z) (res : list Z * Z) : Prop :=
  requires a N -> ensures a N res.

Theorem myfun_correct : forall (a : list Z) (N : Z),
    requires a N -> myfun_spec a N (myfun a N).

Proof.
  Admitted.
