Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Lia.

Open Scope Z_scope.

Fixpoint is_sub_list_at_index_aux
  (main sub : list Z)
  (idx i : Z)
  : bool :=
  match sub with
  | nil => true
  | hsub :: tsub =>
      match List.nth_error main (Z.to_nat (idx + i)) with
      | Some hmain =>
          if Z.eqb hmain hsub then
            is_sub_list_at_index_aux main tsub idx (i + 1)
          else
            false
      | None => false
      end
  end.

Definition is_sub_list_at_index
  (main sub : list Z)
  (idx : Z)
  : bool :=
  is_sub_list_at_index_aux main sub idx 0.

Definition subrange (l : list Z) (start len : Z) : list Z :=
  firstn (Z.to_nat len) (skipn (Z.to_nat start) l).

Definition list_equals (l1 l2 : list Z) : Prop :=
  forall (i : nat), 
    Z.of_nat i < Z.of_nat (length l1) \/ Z.of_nat i < Z.of_nat (length l2) ->
    nth i l1 0%Z = nth i l2 0%Z.

Definition is_sub_list_at_index_spec 
  (main sub : list Z) 
  (idx : Z) 
  (res : bool) : Prop :=
  (Z.of_nat (length sub) <= Z.of_nat (length main) /\
   0 <= idx <= Z.of_nat (length main) - Z.of_nat (length sub)) ->
  res = true <-> 
  list_equals (subrange main idx (Z.of_nat (length sub))) sub.

Theorem is_sub_list_at_index_correct :
  forall (main sub : list Z) (idx : Z),
  Z.of_nat (length sub) <= Z.of_nat (length main) /\
  0 <= idx <= Z.of_nat (length main) - Z.of_nat (length sub) ->
  is_sub_list_at_index_spec main sub idx (is_sub_list_at_index main sub idx).

Proof.
  Admitted.
