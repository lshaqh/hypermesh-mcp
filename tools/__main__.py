"""Entry point for hypermesh-mcp.

Usage:
    hypermesh-mcp          Start the MCP server (stdio transport)
    hypermesh-mcp install  (optional) helper for manual registration
"""

from tools.mcp_server import main

if __name__ == "__main__":
    main()
