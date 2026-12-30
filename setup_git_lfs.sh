#!/usr/bin/env bash
# Set up Git LFS filters for PhoneBot's bundled runtime and model assets.
set -euo pipefail

git rev-parse --show-toplevel
git lfs version
git lfs install

git lfs track 'vendor/**/*.exe'
git lfs track 'vendor/**/*.dll'
git lfs track 'vendor/**/*.bin'
git lfs track 'vendor/**/*.onnx'
git lfs track 'vendor/ollama-models/blobs/**'
git lfs track 'models/piper/*.onnx'

echo "Git LFS rules are configured in .gitattributes."
echo "Review GITHUB_SETUP_INSTRUCTIONS.md before migrating history or pushing."
