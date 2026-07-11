Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint find_odd_numbers_aux (arr : list Z) (index : nat) (acc : list Z) : list Z :=
  match index with
  | O => acc
  | S n =>
      match arr with
      | nil => acc
      | cons hd tl =>
          if Z.eqb (Z.modulo hd 2) 0
          then find_odd_numbers_aux tl n acc
          else find_odd_numbers_aux tl n (hd :: acc)
      end
  end.

Definition find_odd_numbers (arr : list Z) : list Z :=
  rev (find_odd_numbers_aux arr (length arr) nil).

Definition odd_numbers_spec (arr res : list Z) : Prop :=
  res = filter (fun x => negb (Z.eqb (Z.modulo x 2) 0)) arr.

Definition find_odd_numbers_spec (arr res : list Z) : Prop :=
  odd_numbers_spec arr res.

Theorem find_odd_numbers_correct : forall (arr : list Z),
  find_odd_numbers_spec arr (find_odd_numbers arr).

Proof.
  Admitted.
