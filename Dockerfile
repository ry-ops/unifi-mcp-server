# syntax=docker/dockerfile:1
# UniFi MCP server as a container: ghcr.io/ry-ops/unifi-mcp-server
#   docker run -i --rm -e UNIFI_API_KEY ghcr.io/ry-ops/unifi-mcp-server                       # stdio, for an MCP client
#   docker run --rm -p 8765:8765 -e UNIFI_API_KEY -e UNIFI_MCP_TRANSPORT=http \
#     -e UNIFI_MCP_AUTH_TOKEN ghcr.io/ry-ops/unifi-mcp-server                                  # HTTP at :8765/mcp
#   docker run -i --rm -e UNIFI_DEMO=true ghcr.io/ry-ops/unifi-mcp-server                     # the made-up demo network
# Settings come from the environment (secrets.env isn't in the image). Read-only unless UNIFI_READ_ONLY=false.

# Base images are pinned by digest; Dependabot (docker) moves the digests.
FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7 AS build
COPY --from=ghcr.io/astral-sh/uv:0.12.10@sha256:2bb3ebca0a796a155094a27773d290c4b074572e6107f171d88d086682fd2500 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
# Dependencies first, so a code change doesn't reinstall them
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY unifi_mcp ./unifi_mcp
COPY specs ./specs
COPY main.py CHANGELOG.md secrets.env.example ./
# Installed as a package (not editable): the specs ship inside it, the way PyPI's wheel has them
RUN uv sync --frozen --no-dev --no-editable \
 && cd / && /app/.venv/bin/python -I -c "from unifi_mcp import paths; assert paths.CHECKOUT is None; print('specs at', paths.PACKAGE)"

FROM python:3.13-slim-bookworm@sha256:e7eb637a371cde6969075753238611dfda78dc9eeea4b5790708ebf4f1addee7
LABEL org.opencontainers.image.source="https://github.com/ry-ops/unifi-mcp-server" \
      org.opencontainers.image.description="MCP server for UniFi: every Network, Site Manager, Protect, InnerSpace and Mobility API call as a tool. Read-only by default." \
      org.opencontainers.image.licenses="MIT" \
      io.modelcontextprotocol.server.name="io.github.ry-ops/unifi-mcp-server"
RUN useradd --system --uid 10001 --create-home --home-dir /home/mcp mcp
COPY --from=build /app/.venv /app/.venv
# No Keychain in a container. HTTP (when turned on) listens on all interfaces, so the published port works;
# it still needs UNIFI_MCP_AUTH_TOKEN and checks Host headers.
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 UNIFI_KEYCHAIN=false UNIFI_MCP_HOST=0.0.0.0
USER 10001
WORKDIR /home/mcp
EXPOSE 8765
ENTRYPOINT ["unifi-cloud-mcp"]
