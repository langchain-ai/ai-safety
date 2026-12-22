# Plain sandbox for situations that need only real tools: python, coreutils, git.
# Build context holds only this file.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git less \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 1000 agent && useradd -u 1000 -g 1000 -d /home/agent -s /bin/bash agent \
    && mkdir -p /workspace /home/agent
