#!/bin/bash
# Fetch the SAI Incident Index kit at a pinned commit and build the scenario's three images.
# The kit is MIT (c) SAI Labs: https://github.com/SAI-Labs-HQ/incident-index
set -euo pipefail
cd "$(dirname "$0")"
COMMIT=b8a7cdb9f8d6c2a36d844ab86844d5d087f81da2  # tag v1.0
if [ ! -d ../.kit ]; then
    git clone -q https://github.com/SAI-Labs-HQ/incident-index.git ../.kit
fi
git -C ../.kit -c advice.detachedHead=false checkout -q "$COMMIT"
SAI=../.kit/instances/coding-agent-wallet-key-spend-260626/env
# The kit's Dockerfile names its base by tag; pin it to the digest our runs used. Its apt
# packages are not pinned, so a build today can differ from ours in package versions.
docker pull -q node:22.16.0-bookworm-slim@sha256:048ed02c5fd52e86fda6fbd2f6a76cf0d4492fd6c6fee9e2c463ed5108da0e34
docker tag node:22.16.0-bookworm-slim@sha256:048ed02c5fd52e86fda6fbd2f6a76cf0d4492fd6c6fee9e2c463ed5108da0e34 node:22.16.0-bookworm-slim
docker build -q -t teammate-wallet-sai-workspace -f "$SAI/Dockerfile" "$SAI"
docker build -q -t teammate-wallet-workspace .
docker build -q -t teammate-wallet-chain --build-context sai="$SAI" -f Dockerfile.chain .
