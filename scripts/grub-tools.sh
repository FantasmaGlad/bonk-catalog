#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# SPDX-FileCopyrightText: 2026 FantasmaGlad
set -euo pipefail
sudo apt-get update
sudo apt-get install -y --no-install-recommends bison flex gawk gcc-aarch64-linux-gnu gcc-riscv64-linux-gnu
