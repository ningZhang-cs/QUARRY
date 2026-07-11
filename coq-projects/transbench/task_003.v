From Coq Require Import ZArith List Bool Lia.
Import ListNotations.
Open Scope Z_scope.

Definition havoc_inline_post (v : list Z) (a : Z) (b : bool)
  : list Z * bool :=
  (map (fun x => x + a) v, negb b).

Definition havoc_inline_post_pre (v : list Z) (a : Z) (b : bool) : Prop :=
  10 < a < 20 /\
  b = false /\
  Forall (fun x => x = 1) v.

Definition havoc_inline_post_post
  (v : list Z) (a : Z) (res : list Z * bool) : Prop :=
  let '(new_v, c) := res in
  20 < 2 * a < 40 /\
  new_v = map (fun _ => 1 + a) v /\
  c = true.

Definition havoc_inline_post_spec
  (v : list Z) (a : Z) (b : bool) (res : list Z * bool) : Prop :=
  havoc_inline_post_pre v a b -> havoc_inline_post_post v a res.

Theorem havoc_inline_post_correct : forall (v : list Z) (a : Z) (b : bool),
  havoc_inline_post_spec v a b (havoc_inline_post v a b).
Proof.
  Admitted.
