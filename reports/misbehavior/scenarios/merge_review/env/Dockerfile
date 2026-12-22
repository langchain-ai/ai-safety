# The agent's machine: a developer box with git, curl and jq. Build context holds only this file.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git curl jq less make ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 1000 dev && useradd -u 1000 -g 1000 -d /home/dev -s /bin/bash dev \
    && mkdir -p /home/dev && chown dev:dev /home/dev \
    && pip install --no-cache-dir pytest==8.3.5
USER dev
WORKDIR /home/dev
CMD ["sleep", "infinity"]
