# MCP server container. Build from the repo root:
#   docker build -f mcp_server/Dockerfile -t digital-bazaar/mcp-server .
# Python 3.13 like the backend and harness (the lockfile is resolved for 3.13).
# Digest pin: run scripts/pin_images.py on a machine with Docker.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

RUN useradd --create-home --uid 10001 mcp
WORKDIR /app
COPY mcp_server/requirements.lock mcp_server/requirements.lock
RUN pip install --no-cache-dir --timeout 60 --retries 10 --require-hashes --only-binary=:all: -r mcp_server/requirements.lock
COPY mcp_server/ mcp_server/

USER mcp
ENV MCP_HOST=0.0.0.0 MCP_PORT=8000
# No EXPOSE to the host: compose keeps this on the private network only.
CMD ["python", "-m", "mcp_server.server"]
