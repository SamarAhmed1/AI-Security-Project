# MCP server container. Build from the repo root:
#   docker build -f mcp_server/Dockerfile -t digital-bazaar/mcp-server .
# Python 3.13 like the backend and harness (the lockfile is resolved for 3.13).
# Digest pin: run scripts/pin_images.py on a machine with Docker.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
RUN apt-get update && apt-get install -y --no-install-recommends \
    libssl3t64=3.5.10-1~deb13u1 openssl=3.5.10-1~deb13u1 \
    openssl-provider-legacy=3.5.10-1~deb13u1 libzstd1=1.5.7+dfsg-1+deb13u1 \
    libc6=2.41-12+deb13u6 libc-bin=2.41-12+deb13u6 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 mcp
WORKDIR /app
COPY mcp_server/requirements.lock mcp_server/requirements.lock
RUN pip install --no-cache-dir --timeout 60 --retries 10 --require-hashes --only-binary=:all: -r mcp_server/requirements.lock
RUN python -m pip uninstall --yes pip && rm -rf /usr/local/lib/python3.13/ensurepip
COPY mcp_server/ mcp_server/

USER mcp
ENV MCP_HOST=0.0.0.0 MCP_PORT=8000
# No EXPOSE to the host: compose keeps this on the private network only.
CMD ["python", "-m", "mcp_server.server"]
