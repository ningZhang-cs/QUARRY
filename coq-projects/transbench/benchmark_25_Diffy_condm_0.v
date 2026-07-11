Require Import ZArith.
Require Import List.
Require Import Bool.
Import ListNotations.

Open Scope Z_scope.

Fixpoint set_loop (l : list Z) (idx : nat) (val : Z) : list Z :=
  match l, idx with
  | [], _ => []
  | _ :: t, O => val :: t
  | h :: t, S n => h :: set_loop t n val
  end.

Fixpoint init_loop (n : nat) (acc : list Z) : list Z :=
  match n with
  | O => acc
  | S n' => init_loop n' (0 :: acc)
  end.

Fixpoint process_loop (l : list Z) (idx : nat) (N : Z) : list Z :=
  match l, idx with
  | [], _ => []
  | h :: t, O => 
      if Z.even N then (h + 2) :: process_loop t 0 N
      else (h + 1) :: process_loop t 0 N
  | h :: t, S n' => h :: process_loop t n' N
  end.

Definition myfun (a : list Z) (N : Z) : list Z :=
  let initialized := init_loop (Z.to_nat N) a in
  process_loop initialized (Z.to_nat N) N.

Definition myfun_spec (a : list Z) (N : Z) (res : list Z) : Prop :=
  N > 0 /\
  Z.of_nat (length a) = N /\
  forall (k : nat),
    (0 <= Z.of_nat k < N) ->
    Z.even (nth k res 0) = Z.even N.

Theorem myfun_correct : forall (a : list Z) (N : Z),
  N > 0 ->
  Z.of_nat (length a) = N ->
  myfun_spec a N (myfun a N).

Proof.
  Admitted.
