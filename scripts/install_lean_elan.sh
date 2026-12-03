#!/usr/bin/env bash
# Install only the reviewed Elan distribution for the existing Lean verification lane.
set -euo pipefail
install_dir="$(mktemp -d)"
trap 'rm -rf "$install_dir"' EXIT
archive="$install_dir/elan.tar.gz"
curl --fail --silent --show-error --location --retry 3 \
  https://github.com/leanprover/elan/releases/download/v4.4.0/elan-x86_64-unknown-linux-gnu.tar.gz \
  -o "$archive"
printf '%s  %s\n' \
  '0e8250aa2be86c7af929ade68db617af9edc8b9ccf6eaf5ece228250d0d032e2' \
  "$archive" | sha256sum --check --status
tar -xzf "$archive" -C "$install_dir"
export ELAN_HOME="$RUNNER_TEMP/lean-elan"
"$install_dir/elan-init" -y --no-modify-path --default-toolchain none
printf 'ELAN_HOME=%s\n' "$ELAN_HOME" >> "$GITHUB_ENV"
printf '%s/bin\n' "$ELAN_HOME" >> "$GITHUB_PATH"
