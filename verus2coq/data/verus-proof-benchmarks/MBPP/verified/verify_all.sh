#!/bin/bash

SEARCH_DIR="${1:-.}"

find "$SEARCH_DIR" -type f -name "*.rs" | while read -r rs_file; do
  echo "[Start] verifing: $rs_file..."

  verusfmt "$rs_file"
  verus "$rs_file" --multiple-errors 20

  if [ $? -eq 0 ]; then
    echo "[Verified]: $rs_file"
    echo
  else
    echo "[Not Verified]: $rs_file"
    echo
  fi
done
