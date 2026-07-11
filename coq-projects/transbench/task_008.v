From Coq Require Import ZArith List.
Import ListNotations.
Open Scope Z_scope.

Fixpoint reverse_aux (input acc : list Z) : list Z :=
  match input with
  | [] => acc
  | x :: xs => reverse_aux xs (x :: acc)
  end.

Definition reverse (v : list Z) : list Z := reverse_aux v [].

Definition reverse_spec (v res : list Z) : Prop := res = rev v.

Theorem reverse_correct : forall v : list Z,
  reverse_spec v (reverse v).
Proof.
  Admitted.
