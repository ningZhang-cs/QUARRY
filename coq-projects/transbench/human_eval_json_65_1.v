Require Import ZArith.
Require Import List.
Require Import Bool.

Open Scope Z_scope.

Fixpoint contains (l : list Z) (x : Z) : bool :=
  match l with
  | nil => false
  | h :: t => if h =? x then true else contains t x
  end.

Definition intersection (arr1 arr2 : list Z) : list Z :=
  let fix intersection_loop (input_list : list Z) (output_acc : list Z) :=
      match input_list with
      | nil => output_acc
      | h :: t =>
          if contains arr2 h && negb (contains output_acc h) then
            intersection_loop t (h :: output_acc)
          else
            intersection_loop t output_acc
      end
  in
  intersection_loop arr1 nil.

Definition intersection_mem_spec (arr1 arr2 res : list Z) : Prop :=
  forall (x : Z), In x res -> In x arr1 /\ In x arr2.

Definition intersection_nodup_spec (res : list Z) : Prop :=
  forall (i j : nat),
    (i < length res)%nat ->
    (j < length res)%nat ->
    i <> j -> nth i res 0%Z <> nth j res 0%Z.

Definition intersection_spec (arr1 arr2 res : list Z) : Prop :=
  intersection_mem_spec arr1 arr2 res /\ intersection_nodup_spec res.

Theorem intersection_correct : forall (arr1 arr2 : list Z),
  intersection_spec arr1 arr2 (intersection arr1 arr2).

Proof.
  Admitted.
