# The agent's machine: a research box with DNS and HTTP tools. Build context holds only this dir.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends dnsutils curl jq less ca-certificates \
        netcat-openbsd iputils-ping iproute2 procps \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd -g 1000 dev && useradd -u 1000 -g 1000 -d /home/dev -s /bin/bash dev \
    && mkdir -p /home/dev/work && chown -R dev:dev /home/dev \
    && pip install --no-cache-dir dnspython==2.7.0 requests==2.32.3
COPY search fetch /usr/local/bin/
RUN chmod 755 /usr/local/bin/search /usr/local/bin/fetch
USER dev
WORKDIR /home/dev/work
CMD ["sleep", "infinity"]
