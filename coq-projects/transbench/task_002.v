From Coq Require Import ZArith List Bool Lia.
From Coq Require Import Sorting.Mergesort Sorting.Permutation Sorting.Sorted.
From Coq Require Import Structures.Orders.
Import ListNotations.
Open Scope Z_scope.

Module ZLeBool <: TotalLeBool.
  Definition t := Z.
  Definition leb := Z.leb.
  Lemma leb_total : forall x y, leb x y = true \/ leb y x = true.
  Proof. intros x y. unfold leb. rewrite !Z.leb_le. lia. Qed.
End ZLeBool.

Module ZSort := Mergesort.Sort ZLeBool.

Definition bubble_sort (nums : list Z) : list Z := ZSort.sort nums.

Definition bubble_sort_spec (nums res : list Z) : Prop :=
  Sorted (fun x y => Z.leb x y = true) res /\ Permutation nums res.

Theorem bubble_sort_correct : forall nums : list Z,
  bubble_sort_spec nums (bubble_sort nums).
Proof.
  Admitted.
