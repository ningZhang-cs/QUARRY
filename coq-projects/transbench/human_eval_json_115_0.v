From Coq Require Import List.
From Coq Require Import ZArith.
Import ListNotations.

Open Scope Z_scope.

Fixpoint find_even_numbers_aux (arr : list Z) (index : Z) (even_numbers : list Z) : list Z :=
  match arr with
  | [] => even_numbers
  | h :: t =>
      if Z.even h
      then find_even_numbers_aux t (index + 1) (even_numbers ++ [h])
      else find_even_numbers_aux t (index + 1) even_numbers
  end.

Definition find_even_numbers (arr : list Z) : list Z :=
  find_even_numbers_aux arr 0 [].

From Coq Require Import List ZArith.
Import ListNotations.
Open Scope Z_scope.

Definition filter_even (arr : list Z) : list Z :=
  filter Z.even arr.

Definition find_even_numbers_spec (arr : list Z) (res : list Z) : Prop :=
  res = filter_even arr.

Theorem find_even_numbers_correct :
  forall (arr : list Z), find_even_numbers_spec arr (find_even_numbers arr).

Proof.
  Admitted.
