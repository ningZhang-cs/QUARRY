From Coq Require Import ZArith.ZArith.
From Coq Require Import List.
From Coq Require Import Bool.

Import ListNotations.
Open Scope Z_scope.

Fixpoint conditional_average_loop
  (vals_1 : list Z) (vals_2 : list Z)
  (conds_1 : list bool) (conds_2 : list bool)
  (k : nat) (acc : list Z) : list Z :=
  match vals_1, vals_2, conds_1, conds_2 with
  | v1 :: vs1, v2 :: vs2, c1 :: cs1, c2 :: cs2 =>
      let new_avg :=
        if c1 then
          if c2 then (v1 + v2) / 2
          else v1
        else v2 in
      conditional_average_loop vs1 vs2 cs1 cs2 (S k) (new_avg :: acc)
  | _, _, _, _ => rev acc
  end.

Definition conditional_average
  (vals_1 : list Z) (vals_2 : list Z)
  (conds_1 : list bool) (conds_2 : list bool) : list Z :=
  conditional_average_loop vals_1 vals_2 conds_1 conds_2 0 [].

Definition conditional_average_pre
  (vals_1 : list Z) (vals_2 : list Z)
  (conds_1 : list bool) (conds_2 : list bool) : Prop :=
  length vals_1 = length vals_2 /\
  length vals_1 = length conds_1 /\
  length vals_1 = length conds_2 /\
  (forall (i : nat), (i < length vals_1)%nat ->
   nth i conds_1 false = true \/ nth i conds_2 false = true) /\
  (forall (i : nat), (i < length vals_1)%nat ->
   nth i vals_1 0 < 1000) /\
  (forall (i : nat), (i < length vals_2)%nat ->
   nth i vals_2 0 < 1000).

Definition conditional_average_post
  (vals_1 : list Z) (vals_2 : list Z)
  (conds_1 : list bool) (conds_2 : list bool)
  (avgs : list Z) : Prop :=
  length avgs = length vals_1 /\
  (forall (i : nat), (i < length vals_1)%nat ->
   ((nth i conds_1 false = true /\ nth i conds_2 false = true) ->
    nth i avgs 0 = (nth i vals_1 0 + nth i vals_2 0) / 2) /\
   ((nth i conds_1 false = true /\ nth i conds_2 false = false) ->
    nth i avgs 0 = nth i vals_1 0) /\
   ((nth i conds_1 false = false /\ nth i conds_2 false = true) ->
    nth i avgs 0 = nth i vals_2 0)).

Definition conditional_average_spec
  (vals_1 : list Z) (vals_2 : list Z)
  (conds_1 : list bool) (conds_2 : list bool)
  (res : list Z) : Prop :=
  conditional_average_pre vals_1 vals_2 conds_1 conds_2 ->
  conditional_average_post vals_1 vals_2 conds_1 conds_2 res.

Theorem conditional_average_correct :
  forall (vals_1 vals_2 : list Z)
         (conds_1 conds_2 : list bool),
  conditional_average_spec vals_1 vals_2 conds_1 conds_2
    (conditional_average vals_1 vals_2 conds_1 conds_2).

Proof.
  Admitted.
