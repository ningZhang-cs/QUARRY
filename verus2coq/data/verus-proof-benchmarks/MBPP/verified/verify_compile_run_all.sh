#!/bin/bash

SEARCH_DIR="${1:-.}"

find "$SEARCH_DIR" -type f -name "*.rs" | while read -r rs_file; do
  echo "[Start] verifing and compiling: $rs_file..."

  base_name=$(basename "$rs_file" .rs)

  verusfmt "$rs_file"
  verus "$rs_file" --compile --multiple-errors 20

  if [ $? -eq 0 ]; then
    echo "[Verified] and [Compiled]: $rs_file"
    echo "[Run] Tests: $rs_file"
    ./$base_name
    if [ $? -eq 0 ]; then
      echo "[Passed] Tests: $rs_file"
    else
      echo "[Falied] Tests: $rs_file"
    fi

    if [ -e "$base_name" ]; then
      echo "[Removed] compiled file: $base_name"
      rm $base_name
    else
      echo "[Not Found] compiled file: $base_name"
    fi
  else
    echo "[Not Verified]: $rs_file"
  fi
   echo
done
