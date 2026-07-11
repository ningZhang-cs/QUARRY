From Coq Require Import ZArith List Bool Lia.
Import ListNotations.
Open Scope Z_scope.

Definition all_pairs (n : nat) : list (nat * nat) :=
  flat_map
    (fun i => map (fun j => (i, j)) (seq (S i) (n - S i)))
    (seq 0 n).

Definition pair_good
  (nums : list Z) (target : Z) (p : nat * nat) : bool :=
  Z.eqb (nth (fst p) nums 0 + nth (snd p) nums 0) target.

Definition two_sum (nums : list Z) (target : Z) : option (nat * nat) :=
  find (pair_good nums target) (all_pairs (length nums)).

Definition two_sum_requires (nums : list Z) (target : Z) : Prop :=
  exists i j : nat,
    (i < j)%nat /\ (j < length nums)%nat /\
    nth i nums 0 + nth j nums 0 = target.

Definition two_sum_spec
  (nums : list Z) (target : Z) (res : option (nat * nat)) : Prop :=
  exists i j : nat,
    res = Some (i, j) /\
    (i < j)%nat /\ (j < length nums)%nat /\
    nth i nums 0 + nth j nums 0 = target.

Theorem two_sum_correct : forall (nums : list Z) (target : Z),
  two_sum_requires nums target ->
  two_sum_spec nums target (two_sum nums target).
Proof.
  Admitted.
