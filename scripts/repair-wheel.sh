#!/usr/bin/env bash
# Repair a single Linux wheel for manylinux.
#
# By default, auditwheel repair must succeed so static-only dependency wheels
# cannot silently mask a broken platform wheel. Pass --allow-pure-retag for
# static library packages (e.g. halide-zlib, halide-v8) that intentionally
# contain no ELF executables or shared objects.

set -euo pipefail

allow_pure_retag=false
if [[ "${1:-}" == "--allow-pure-retag" ]]; then
  allow_pure_retag=true
  shift
fi

if [[ "$#" -lt 2 || "$#" -gt 3 ]]; then
  echo "Usage: $0 [--allow-pure-retag] <manylinux-plat> <dist-dir> [wheel-prefix]" >&2
  exit 2
fi

platform="$1"
dist_dir="$2"
wheel_prefix="${3:-}"

shopt -s nullglob

check_single_wheel() {
  local phase="$1"
  local wheels=("$dist_dir"/*.whl)
  if [[ "${#wheels[@]}" -ne 1 ]]; then
    echo "Expected exactly one wheel in $dist_dir ($phase), found: ${wheels[*]:-<none>}" >&2
    exit 1
  fi
  local wheel_name
  wheel_name="$(basename "${wheels[0]}")"
  if [[ -n "$wheel_prefix" && "$wheel_name" != "${wheel_prefix}-"*.whl ]]; then
    echo "Expected wheel matching ${wheel_prefix}-*.whl in $dist_dir ($phase), found: $wheel_name" >&2
    exit 1
  fi
  printf '%s\n' "${wheels[0]}"
}

wheel="$(check_single_wheel "before repair")"

if output="$(auditwheel repair --plat "$platform" -w "$dist_dir" "$wheel" 2>&1)"; then
  echo "$output"
else
  status=$?
  echo "$output"
  if [[ "$allow_pure_retag" != true ]] || ! grep -q "does not look like a platform wheel" <<<"$output"; then
    exit "$status"
  fi
  pip install wheel
  wheel tags --platform-tag "$platform" --remove "$wheel"
fi

rm -f "$dist_dir"/*-linux_*.whl
check_single_wheel "after repair" >/dev/null
