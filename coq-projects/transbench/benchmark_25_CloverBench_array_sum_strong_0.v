Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint sum_aux (a b : list Z) (n : nat) : list Z :=
  match a, b with
  | a_hd :: a_tl, b_hd :: b_tl =>
      let current_sum := (a_hd + b_hd)%Z in
      current_sum :: sum_aux a_tl b_tl (S n)
  | _, _ => nil
  end.

Definition sum (a b : list Z) : list Z :=
  sum_aux a b 0.

Definition list_length_eq {A: Type} (a b: list A) : Prop :=
  length a = length b.

Definition list_index_bounded {A: Type} (v: list A) (i: nat) : Prop :=
  (i < length v)%nat.

Definition list_elem_sum_lt (a b: list Z) (i: nat) : Prop :=
  (nth i a 0%Z + nth i b 0%Z < 1000)%Z.

Definition sum_pre (a b: list Z) : Prop :=
  (Z.of_nat (length a) <= 100)%Z /\
  list_length_eq a b /\
  (forall (i: nat), list_index_bounded a i -> list_elem_sum_lt a b i).

Definition sum_post (a b: list Z) (res: list Z) : Prop :=
  list_length_eq a res /\
  (forall (i: nat), list_index_bounded a i -> 
   (nth i res 0%Z = (nth i a 0%Z + nth i b 0%Z)%Z)).

Definition sum_spec (a b res: list Z) : Prop :=
  sum_pre a b -> sum_post a b res.

Theorem sum_correct: forall (a b: list Z), sum_pre a b -> sum_spec a b (sum a b).

Proof.
  Admitted.
