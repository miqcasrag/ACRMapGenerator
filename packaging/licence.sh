#!/usr/bin/env bash
# The licence the installer shows (packaging/acrmg.nsi) and installs, LICENSE.txt: the official build's terms of use
# (TERMS.md, as plain text), which licences, then both texts.
# One line per paragraph and short rules: the installer's licence box wraps the lines itself.
# Usage: packaging/licence.sh <version> <out file>   (run from the repository root)
set -euo pipefail
rule='----------------------------------------'

# A file's paragraphs as one line each (its lines joined, no indents), with CRLF.
unwrap() {
  awk '
    { sub(/\r$/, ""); sub(/^[[:space:]]+/, "") }
    /^$/ { if (p != "") print p "\r"; p = ""; print "\r"; next }
    { p = (p == "") ? $0 : p " " $0 }
    END { if (p != "") print p "\r" }
  ' "$1"
}

{
  printf 'ACR Map Generator %s\r\n' "$1"
  printf 'https://github.com/icq4ever/ACRMapGenerator\r\n\r\n'
  printf 'Copyright (c) Yi donghoon & ACR Map Generator contributors\r\n\r\n%s\r\n\r\n' "$rule"
  # TERMS.md as plain text: no heading marks, bold, link brackets or code marks
  unwrap TERMS.md | sed -E 's/^#+ //; s/\*\*//g; s/[<>`]//g'
  printf '\r\n%s\r\n\r\n' "$rule"
  printf 'Licensed under either of the MIT License or the Apache License 2.0, at your option. Both texts follow. '
  printf 'The software it uses and the data it downloads are listed with their licences in THIRD_PARTY_NOTICES.md, '
  printf 'installed next to the program.\r\n\r\n'
  printf 'It includes the builder (builder\\): ACR Extra Stages by cherrymcgerry, '
  printf 'https://github.com/cherrymcgerry/acr-extrastages, with changes made for ACR Map Generator. '
  printf '%s. Licensed under either of the MIT License or the Apache License 2.0, at your option; ' "$(grep -m1 '^Copyright' builder/LICENSE-MIT | tr -d '\r')"
  printf 'its licence files and third-party notices are in builder\\ in the installed program.\r\n\r\n%s\r\n\r\n' "$rule"
  unwrap LICENSE-MIT
  printf '\r\n%s\r\n\r\n' "$rule"
  unwrap LICENSE-APACHE
} > "$2"
