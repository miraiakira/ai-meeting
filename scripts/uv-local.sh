#!/bin/sh
set -eu
root="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$root/.cache/uv}"
export UV_PYTHON_INSTALL_DIR="${UV_PYTHON_INSTALL_DIR:-$root/.cache/python}"
export UV_PYTHON_BIN_DIR="${UV_PYTHON_BIN_DIR:-$root/.cache/bin}"
cd "$root/apps/api"
exec uv "$@"
