# Short-lived helper that sets iptables rules inside an agent container's network namespace
# (docker run --network container:<agent> --cap-add NET_ADMIN). The agent itself has no caps.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends iptables \
    && rm -rf /var/lib/apt/lists/*
