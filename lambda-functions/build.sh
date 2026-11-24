#!/usr/bin/env bash
# Packages each Lambda (code + dependencies) into dist/<name>.zip
set -euo pipefail
cd "$(dirname "$0")"
rm -rf dist && mkdir -p dist/deps
pip install -q -r requirements.txt -t dist/deps --platform manylinux2014_x86_64 --only-binary=:all: --python-version 3.12 --implementation cp
for fn in index-photos search-photos; do
  rm -rf "dist/$fn" && mkdir -p "dist/$fn"
  cp -r dist/deps/. "dist/$fn/"
  cp "$fn"/*.py "dist/$fn/"
  (cd "dist/$fn" && zip -qr "../$fn.zip" .)
  echo "built dist/$fn.zip"
done
