Require Import ZArith.
Require Import List.
Require Import Bool.
Require Import Lia.

Open Scope Z_scope.

Fixpoint sub_array_at_index_aux (main sub : list Z) (idx i : nat) : bool :=
  match sub with
  | nil => true
  | hd::tl =>
      match nth_error main (idx + i) with
      | Some x =>
          if Z.eqb x hd
          then sub_array_at_index_aux main tl idx (S i)
          else false
      | None => false
      end
  end.

Definition sub_array_at_index (main sub : list Z) (idx : nat) : bool :=
  sub_array_at_index_aux main sub idx 0.

Definition list_sublist_at_idx (main sub : list Z) (idx : Z) : Prop :=
  forall (i : nat), (i < length sub)%nat ->
    nth i sub 0 = nth (Z.to_nat idx + i)%nat main 0.

Definition sub_array_at_index_spec (main sub : list Z) (idx : nat) (res : bool) : Prop :=
  (Z.of_nat (length sub) <= Z.of_nat (length main) /\
   0 <= Z.of_nat idx <= Z.of_nat (length main) - Z.of_nat (length sub)) ->
  (res = true <-> list_sublist_at_idx main sub (Z.of_nat idx)).

Theorem sub_array_at_index_correct :
  forall (main sub : list Z) (idx : nat),
    Z.of_nat (length sub) <= Z.of_nat (length main) /\
    0 <= Z.of_nat idx <= Z.of_nat (length main) - Z.of_nat (length sub) ->
    sub_array_at_index_spec main sub idx (sub_array_at_index main sub idx).
Proof.
  Admitted.
