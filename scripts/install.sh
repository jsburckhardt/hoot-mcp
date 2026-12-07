#!/usr/bin/env bash
# Install a tagged hoot-mcp release on Linux/macOS without sudo (docs/release.md, "Consuming").
#
#   bash scripts/install.sh [TAG] [PREFIX]
#
# TAG     release tag, e.g. v0.6.0 (env HOOT_TAG; default: latest release)
# PREFIX  install dir (env HOOT_PREFIX; default: ~/.local/share/hoot-mcp/TAG)
#
# Steps: advisory tag check -> gh release download -> sha256 check of all assets ->
# uv venv -> hash-enforced dependencies (requirements.lock) -> wheel with --no-deps -> hoot --version.
# Needs: gh (signed in), uv. Each version gets its own prefix, so versions live side by side.
set -euo pipefail

REPO="jsburckhardt/hoot-mcp"
TAG_RE='^v[0-9]+\.[0-9]+\.[0-9]+([a-z0-9.]*)?$'

usage() { sed -n '2,11s/^# \{0,1\}//p' "$0"; }
die() { echo "error: $*" >&2; exit 1; }
warn() { echo "warning: $*" >&2; }

case "${1:-}" in -h | --help) usage; exit 0 ;; esac
[ "$#" -le 2 ] || { usage >&2; exit 2; }

command -v gh >/dev/null || die "gh (GitHub CLI) is required: https://cli.github.com"
command -v uv >/dev/null || die "uv is required: https://docs.astral.sh/uv/"

tag="${1:-${HOOT_TAG:-}}"
if [ -z "$tag" ]; then
  tag="$(gh release view --repo "$REPO" --json tagName --jq .tagName)"
fi
[[ "$tag" =~ $TAG_RE ]] || die "refusing unsafe or invalid tag (expected vX.Y.Z[suffix])"
version="${tag#v}"
prefix="${2:-${HOOT_PREFIX:-$HOME/.local/share/hoot-mcp/$tag}}"
hoot="$prefix/venv/bin/hoot"

# Idempotent: a complete install is left alone; a partial one must be removed by the user.
if [ -x "$hoot" ] && "$hoot" --version >/dev/null 2>&1; then
  echo "hoot $tag is already installed: $hoot"
  exit 0
fi
[ ! -e "$prefix" ] || die "$prefix exists but holds no working install; remove it and re-run"

# Advisory: signed tags cannot be enforced on this repo (docs/release.md), so only warn.
ref="$(gh api "repos/$REPO/git/ref/tags/$tag" --jq '.object.type + " " + .object.sha')" \
  || die "tag $tag not found in $REPO"
read -r ref_type ref_sha <<<"$ref"
verified="false"
if [ "$ref_type" = "tag" ]; then
  verified="$(gh api "repos/$REPO/git/tags/$ref_sha" --jq .verification.verified || echo false)"
fi
[ "$verified" = "true" ] || warn "tag $tag is not a GitHub-verified signed tag (advisory only)"

tmp="$(mktemp -d)"
cleanup() {
  rm -rf "$tmp"
  if [ "${ok:-0}" != 1 ] && [ "${created:-0}" = 1 ]; then rm -rf "$prefix"; fi
}
trap cleanup EXIT

echo "Downloading $tag release assets..."
gh release download "$tag" --repo "$REPO" --dir "$tmp"

echo "Checking SHA256SUMS..."
if command -v sha256sum >/dev/null; then
  (cd "$tmp" && sha256sum -c --strict SHA256SUMS)
else
  (cd "$tmp" && shasum -a 256 -c --strict SHA256SUMS)
fi

shopt -s nullglob
wheels=("$tmp"/hoot_mcp-"$version"-*.whl)
[ "${#wheels[@]}" -eq 1 ] || die "expected exactly one hoot_mcp-$version wheel in the release"
[ -f "$tmp/requirements.lock" ] || die "requirements.lock missing from the release"
# Every file we install must be covered by SHA256SUMS.
for f in "$(basename "${wheels[0]}")" requirements.lock; do
  grep -q "  $f\$" "$tmp/SHA256SUMS" || die "$f is not listed in SHA256SUMS"
done

echo "Installing into $prefix..."
mkdir -p "$(dirname "$prefix")"
created=1
uv venv "$prefix/venv" --python 3.12
export VIRTUAL_ENV="$prefix/venv"
uv pip install --require-hashes -r "$tmp/requirements.lock"
uv pip install --no-deps "${wheels[0]}"

"$hoot" --version
ok=1

cat <<EOF

Installed: $hoot

MCP client config (stdio), e.g. Claude Desktop-style JSON; see README "Configure an MCP client":
{
  "mcpServers": {
    "hoot": {
      "command": "$hoot",
      "args": ["serve"],
      "env": {
        "HOOT_CLIENT_ID": "<your-client-id>",
        "HOOT_TIMEZONE": "Europe/London",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/<your-uid>/bus"
      }
    }
  }
}
EOF
