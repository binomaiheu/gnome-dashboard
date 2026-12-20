#!/usr/bin/env bash
# Puts PyGObject's Cairo bridge into the project's virtualenv without root.
#
# The proper fix is:  sudo apt install python3-gi-cairo
# Use this only when you cannot install system packages. It downloads that same
# Ubuntu/Debian package with apt (no root needed for a download) and unpacks its
# single compiled module into .venv/lib/gi-cairo, where gnome-dashboard looks.
set -euo pipefail

project="$(cd "$(dirname "$0")/.." && pwd)"
venv="${1:-$project/.venv}"
[ -d "$venv" ] || { echo "no virtualenv at $venv (create it first: uv venv --system-site-packages)" >&2; exit 1; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"
apt download python3-gi-cairo
dpkg-deb -x python3-gi-cairo_*.deb unpacked
module="$(find unpacked -name '_gi_cairo*.so' | head -n 1)"
[ -n "$module" ] || { echo "the package did not contain the expected module" >&2; exit 1; }

mkdir -p "$venv/lib/gi-cairo"
cp "$module" "$venv/lib/gi-cairo/"
echo "installed $(basename "$module") into $venv/lib/gi-cairo"
