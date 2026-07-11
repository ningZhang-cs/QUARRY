From Coq Require Import List.
From Coq Require Import ZArith.
Import ListNotations.
Open Scope Z_scope.

Fixpoint max_length_list_loop (seq : list (list Z)) (max_list : list Z) (index : nat) : list Z :=
  match index with
  | O => max_list
  | S idx' =>
      match seq with
      | [] => max_list
      | hd :: tl =>
          if Nat.ltb (List.length hd) (List.length max_list)
          then max_length_list_loop tl max_list idx'
          else max_length_list_loop tl hd idx'
      end
  end.

Definition max_length_list (seq : list (list Z)) : option (list Z) :=
  match seq with
  | [] => None
  | hd :: tl =>
      Some (max_length_list_loop tl hd (List.length tl))
  end.

Require Import Coq.ZArith.ZArith.
Require Import Coq.Lists.List.
Import ListNotations.

Definition max_length_list_spec (seq : list (list Z)) (res : option (list Z)) : Prop :=
  match res with
  | None => seq = []
  | Some max_list =>
      seq <> [] /\
      (forall (k : nat),
          (k < length seq)%nat ->
          length max_list >= length (nth k seq [])) /\
      (exists (k : nat),
          (k < length seq)%nat /\
          max_list = nth k seq [])
  end.

Theorem max_length_list_correct : forall (seq : list (list Z)),
    max_length_list_spec seq (max_length_list seq).

Proof.
  Admitted.
