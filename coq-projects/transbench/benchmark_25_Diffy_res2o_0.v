Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint set {A : Type} (l : list A) (idx : nat) (val : A) : list A :=
  match l, idx with
  | nil, _ => nil
  | _ :: xs, O => val :: xs
  | x :: xs, S n => x :: set xs n val
  end.

Fixpoint get {A : Type} (l : list A) (idx : nat) : option A :=
  match l, idx with
  | nil, _ => None
  | x :: _, O => Some x
  | _ :: xs, S n => get xs n
  end.

Fixpoint init_loop (n : nat) (val : Z) : list Z :=
  match n with
  | O => nil
  | S n' => val :: init_loop n' val
  end.

Fixpoint sum_loop (l : list Z) (n : nat) (acc : Z) : Z :=
  match n, l with
  | O, _ => acc
  | S n', x :: xs => sum_loop xs n' (acc + x)
  | _, nil => acc
  end.

Definition myfun (a b c sum : list Z) (N : Z) : (list Z * list Z * list Z * list Z) :=
  let n_nat := Z.to_nat N in
  let a' := init_loop n_nat 1 in
  let b' := init_loop n_nat 1 in
  let c' := init_loop n_nat 1 in
  let sum1 := sum_loop a' n_nat 0 in
  let sum2 := sum_loop b' n_nat sum1 in
  let total := sum_loop c' n_nat sum2 in
  (a', b', c', set sum 0 total).

Definition old {A} (x: A) : A := x.

Definition len {A} (l: list A) : Z := Z.of_nat (length l).

Definition list_nth {A} (l: list A) (i: nat) (default: A) : A :=
  match get l i with
  | Some x => x
  | None => default
  end.

Definition myfun_spec (a b c sum : list Z) (N : Z) (res : list Z * list Z * list Z * list Z) : Prop :=
  N > 0 /\
  len (old a) = N /\
  len (old b) = N /\
  len (old c) = N /\
  len (old sum) = 1 /\
  N < 1000 /\
  match res with
  | (a', b', c', sum') => list_nth sum' 0 0 <= 3 * N
  end.

Theorem myfun_correct: forall (a b c sum : list Z) (N : Z),
  N > 0 ->
  len (old a) = N ->
  len (old b) = N ->
  len (old c) = N ->
  len (old sum) = 1 ->
  N < 1000 ->
  myfun_spec a b c sum N (myfun a b c sum N).

Proof.
  Admitted.
