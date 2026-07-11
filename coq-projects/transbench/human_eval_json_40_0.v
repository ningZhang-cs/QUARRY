From Coq Require Import ZArith.
From Coq Require Import List.
From Coq Require Import Bool.

Open Scope Z_scope.

Fixpoint smallest_num_loop (nums : list Z) (index : nat) (current_min : Z) : Z :=
  match index with
  | O => current_min
  | S n =>
      match nth_error nums n with
      | Some x =>
          if Z.ltb x current_min
          then smallest_num_loop nums n x
          else smallest_num_loop nums n current_min
      | None => current_min
      end
  end.

Definition smallest_num (nums : list Z) : option Z :=
  match nums with
  | nil => None
  | first :: rest => Some (smallest_num_loop nums (length nums) first)
  end.

Definition smallest_num_spec (nums : list Z) (res : option Z) : Prop :=
  match res with
  | None => nums = nil
  | Some min =>
      nums <> nil /\
      (forall (i : nat), (i < length nums)%nat -> 
         min <= nth i nums 0%Z) /\
      (exists (i : nat), (i < length nums)%nat /\
         nth i nums 0%Z = min)
  end.

Theorem smallest_num_correct : forall (nums : list Z),
  nums <> nil -> smallest_num_spec nums (smallest_num nums).

Proof.
  Admitted.
