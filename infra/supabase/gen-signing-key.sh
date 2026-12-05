#!/usr/bin/env bash
# Create infra/supabase/signing_keys.json (ES256) for the local Supabase stack, once.
# The file holds a private key: it is git-ignored and must never be committed.
set -euo pipefail
cd "$(dirname "$0")"
if [[ -s signing_keys.json ]]; then
  exit 0
fi
# Run the CLI from an empty folder: inside the project it loads config.toml, which points
# at the signing_keys.json we are about to create, and fails because it does not exist.
scratch="$(mktemp -d)"
trap 'rm -rf "${scratch}"' EXIT
key="$(cd "${scratch}" && supabase gen signing-key --algorithm ES256)"
# Older CLIs print one JWK object; the config expects an array of keys.
if [[ "${key}" == \[* ]]; then
  printf '%s\n' "${key}" > signing_keys.json
else
  printf '[%s]\n' "${key}" > signing_keys.json
fi
chmod 600 signing_keys.json
echo "Created infra/supabase/signing_keys.json"
