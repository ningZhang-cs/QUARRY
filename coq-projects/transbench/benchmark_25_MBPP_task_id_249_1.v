Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint contains (l : list Z) (x : Z) : bool :=
  match l with
  | nil => false
  | h :: t => if Z.eqb h x then true else contains t x
  end.

Fixpoint intersection_loop (arr1 arr2 output : list Z) : list Z :=
  match arr1 with
  | nil => output
  | h :: t =>
      if contains arr2 h && negb (contains output h)
      then intersection_loop t arr2 (h :: output)
      else intersection_loop t arr2 output
  end.

Definition intersection (arr1 arr2 : list Z) : list Z :=
  intersection_loop arr1 arr2 nil.

Definition contains_spec (l : list Z) (x : Z) : Prop :=
  In x l.

Fixpoint no_duplicates (l : list Z) : Prop :=
  match l with
  | nil => True
  | h :: t => ~ In h t /\ no_duplicates t
  end.

Definition intersection_spec (arr1 arr2 : list Z) (res : list Z) : Prop :=
  (forall (i : nat), (i < length res)%nat ->
   contains_spec arr1 (nth i res 0%Z) /\
   contains_spec arr2 (nth i res 0%Z)) /\
  (forall (i j : nat),
   (i < length res)%nat ->
   (j < length res)%nat ->
   Z.of_nat i < Z.of_nat j ->
   nth i res 0%Z <> nth j res 0%Z) /\
  no_duplicates res.

Theorem intersection_correct : forall (arr1 arr2 : list Z),
  intersection_spec arr1 arr2 (intersection arr1 arr2).

Proof.
  Admitted.
