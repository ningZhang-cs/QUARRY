From Coq Require Import ZArith List Lia.
Import ListNotations.
Open Scope Z_scope.

Fixpoint reverse_prefix_aux
  (remaining : list Z) (n : nat) (acc : list Z) : list Z :=
  match n, remaining with
  | O, _ => acc ++ remaining
  | S n', x :: xs => reverse_prefix_aux xs n' (x :: acc)
  | S _, [] => acc
  end.

Definition reverse_to_k (l : list Z) (n : nat) : list Z :=
  reverse_prefix_aux l n [].

Definition reverse_to_k_spec
  (l : list Z) (n : nat) (res : list Z) : Prop :=
  res = rev (firstn n l) ++ skipn n l.

Theorem reverse_to_k_correct : forall (l : list Z) (n : nat),
  (0 < n < length l)%nat ->
  reverse_to_k_spec l n (reverse_to_k l n).
Proof.
  Admitted.
