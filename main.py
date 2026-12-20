# main.py: run the server from a git checkout (uv run python main.py), as existing MCP client configs do.
# The server itself is unifi_mcp/server.py; installed from PyPI it runs as `unifi-cloud-mcp`.
import sys

from unifi_mcp import server

if __name__ == "__main__":
    server.main()
else:  # `import main` (the tests, older configs) gets the server module itself
    sys.modules[__name__] = server
