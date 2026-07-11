From Coq Require Import List.
From Coq Require Import ZArith.
From Coq Require Import Bool.
From Coq Require Import String.
From Coq Require Import Ascii.
Import ListNotations.

Open Scope Z_scope.
Open Scope char_scope.

Fixpoint count_frequency_aux (s : list ascii) (c : ascii) (acc : Z) : Z :=
  match s with
  | [] => acc
  | h :: t => if (h =? c)%char then
                count_frequency_aux t c (acc + 1)
              else
                count_frequency_aux t c acc
  end.

Definition count_frequency (s : list ascii) (c : ascii) : Z :=
  count_frequency_aux s c 0.

Fixpoint first_repeated_char_aux
  (s : list ascii)
  (idx : Z)
  : option (Z * ascii) :=
  match s with
  | [] => None
  | h :: t =>
      if count_frequency s h >? 1 then
        Some (idx, h)
      else
        first_repeated_char_aux t (idx + 1)
  end.

Definition first_repeated_char (s : list ascii) : option (Z * ascii) :=
  first_repeated_char_aux s 0.

Definition count_frequency_rcr (seq : list ascii) (key : ascii) : Z :=
  Z.of_nat (count_occ ascii_dec seq key).

Definition first_repeated_char_spec (s : list ascii) (res : option (Z * ascii)) : Prop :=
  match res with
  | Some (idx, rp_char) => count_frequency s rp_char > 1
  | None => forall (c : ascii), count_frequency s c <= 1
  end.

Theorem first_repeated_char_correct : forall (s : list ascii),
    first_repeated_char_spec s (first_repeated_char s).

Proof.
  Admitted.
