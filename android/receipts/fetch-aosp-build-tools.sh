#!/usr/bin/env bash
# Pin Android 15 (SDK 35) / build tools 35.0.0 from official AOSP source.
# The files are downloaded into a build-only directory, not redistributed.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
dest="${1:?absolute destination directory required}"
[[ "$dest" == /* ]] || exit 2
mkdir -p "$dest"
base='https://android.googlesource.com/platform/prebuilts/sdk/+/1f359de81be0287e8be26dfb0af2a694423e728c'
while read -r hash file; do
  test -n "$hash" && test -n "$file"
  mkdir -p "$dest/$(dirname "$file")"
  if [[ -f "$dest/$file" ]] && printf '%s  %s\n' "$hash" "$dest/$file" | sha256sum --status -c; then
    continue
  fi
  tmp="$(mktemp "$dest/.aosp-download.XXXXXX")"
  trap 'rm -f "$tmp"' EXIT
  curl --fail --silent --show-error --location --retry 3 --max-time 180 "$base/$file?format=TEXT" | base64 --decode >"$tmp"
  printf '%s  %s\n' "$hash" "$tmp" | sha256sum -c
  mv "$tmp" "$dest/$file"
  trap - EXIT
done < "$src/aosp-build-tools.sha256"
(cd "$dest" && sha256sum -c "$src/aosp-build-tools.sha256")
chmod 755 "$dest"/tools/linux/bin/{aapt,aapt2,apksigner,d8,zipalign}
# AOSP stores jars as siblings of bin; shell launchers use SDK layout bin/lib.
ln -sfn ../lib "$dest/tools/linux/bin/lib"
"$dest/tools/linux/bin/aapt2" version
"$dest/tools/linux/bin/d8" --version
"$dest/tools/linux/bin/apksigner" version
