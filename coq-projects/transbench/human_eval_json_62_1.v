From Coq Require Import List ZArith String.
From Coq Require Import Ascii.
Import ListNotations.

Fixpoint count_frequency_rcr (chars : list ascii) (target : ascii) : Z :=
  match chars with
  | [] => 0%Z
  | h :: t => 
      (if Ascii.eqb h target then 1 else 0) + count_frequency_rcr t target
  end.

Fixpoint find_first_repeated_aux 
  (chars : list ascii) 
  (index : Z) 
  : option (Z * ascii) :=
  match chars with
  | [] => None
  | h :: t =>
      if Z.ltb 1%Z (count_frequency_rcr chars h) then
        Some (index, h)
      else
        find_first_repeated_aux t (index + 1)%Z
  end.

Definition first_repeated_char (str1 : list ascii) : option (Z * ascii) :=
  find_first_repeated_aux str1 0%Z.

Definition count_frequency_rcr_spec (seq : list ascii) (key : ascii) : Z :=
  match seq with
  | [] => 0%Z
  | _ =>
      (count_frequency_rcr (removelast seq) key) + 
      (if Ascii.eqb (last seq (Ascii.ascii_of_nat 0%nat)) key then 1%Z else 0%Z)
  end.

Definition first_repeated_char_spec (str1 : list ascii) (res : option (Z * ascii)) : Prop :=
  match res with
  | Some (idx, rp_char) => Z.ltb 1%Z (count_frequency_rcr_spec str1 rp_char) = true
  | None => True
  end.

Theorem first_repeated_char_correct : 
  forall (str1 : list ascii), first_repeated_char_spec str1 (first_repeated_char str1).

Proof.
  Admitted.
