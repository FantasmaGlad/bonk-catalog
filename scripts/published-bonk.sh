#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
# Usage: published-bonk.sh <tag>; prints the path of the Linux x86_64 bonk of that release.
set -euo pipefail
version=$1
archive="bonk-${version#v}-linux-x86_64.tar.gz"
folder="$RUNNER_TEMP/bonk"
gh release download "$version" --repo FantasmaGlad/Bonk --pattern "$archive" --pattern SHA256SUMS --dir "$folder" >&2
(cd "$folder" && sha256sum --check --ignore-missing SHA256SUMS >&2)
gh attestation verify "$folder/$archive" --repo FantasmaGlad/Bonk >&2
tar -xzf "$folder/$archive" -C "$folder"
bonk=$(find "$folder" -type f -name bonk -perm -u+x -print -quit)
test -n "$bonk"
echo "$bonk"
