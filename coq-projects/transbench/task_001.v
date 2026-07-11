From Coq Require Import ZArith List Bool Lia.
Import ListNotations.
Open Scope Z_scope.

Fixpoint list_eqb (xs ys : list Z) : bool :=
  match xs, ys with
  | [], [] => true
  | x :: xs', y :: ys' => Z.eqb x y && list_eqb xs' ys'
  | _, _ => false
  end.

Definition subrange (l : list Z) (start len : nat) : list Z :=
  firstn len (skipn start l).

Definition candidate_windows (main sub : list Z) : list (list Z) :=
  map (fun k => subrange main k (length sub))
      (seq 0 (S (length main - length sub))).

Definition is_sub_list (main sub : list Z) : bool :=
  existsb (list_eqb sub) (candidate_windows main sub).

Definition is_sub_list_spec (main sub : list Z) (res : bool) : Prop :=
  res = true <->
  exists k : nat,
    (k <= length main - length sub)%nat /\
    subrange main k (length sub) = sub.

Theorem is_sub_list_correct : forall (main sub : list Z),
  (length sub <= length main)%nat ->
  is_sub_list_spec main sub (is_sub_list main sub).
Proof.
  Admitted.
