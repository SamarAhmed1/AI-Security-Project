# MCP server container. Build from the repo root:
#   docker build -f mcp_server/Dockerfile -t digital-bazaar/mcp-server .
# TODO(platform): replace the tag with the pinned digest from SC-07
#   (python:3.12-slim@sha256:...) and install from a hash-locked uv.lock.
FROM python:3.12-slim

RUN useradd --create-home --uid 10001 mcp
WORKDIR /app
COPY mcp_server/requirements.txt mcp_server/requirements.txt
RUN pip install --no-cache-dir --timeout 60 --retries 10 -r mcp_server/requirements.txt
COPY mcp_server/ mcp_server/

USER mcp
ENV MCP_HOST=0.0.0.0 MCP_PORT=8000
# No EXPOSE to the host: compose keeps this on the private network only.
CMD ["python", "-m", "mcp_server.server"]
