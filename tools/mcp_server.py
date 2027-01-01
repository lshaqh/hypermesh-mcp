"""MCP Server for searching HyperMesh Tcl command documentation.

Provides a three-layer search (keyword, fuzzy, description) over a
pre-built index of HyperMesh Tcl commands, enabling AI assistants to
quickly find and reference command documentation when writing HyperMesh
Tcl scripts.
"""

import json
import os
import re
import sys
from pathlib import Path
from typing import Optional

from mcp.server.fastmcp import FastMCP

# Load command routes
_ROUTES_PATH = str(Path(__file__).resolve().parent / "routes.json")
_ROUTES: list[dict] = []
if os.path.exists(_ROUTES_PATH):
    with open(_ROUTES_PATH, encoding="utf-8") as f:
        _ROUTES = json.load(f).get("routes", [])


# ---------------------------------------------------------------------------
# Tokenizer (supports CJK characters)
# ---------------------------------------------------------------------------

def _tokenize(text: str) -> list[str]:
    """Split text into tokens: words, individual CJK chars, punctuation-separated segments."""
    tokens: list[str] = []
    current: list[str] = []
    for ch in text:
        if "一" <= ch <= "鿿" or "㐀" <= ch <= "䶿":
            if current:
                tokens.append("".join(current))
                current = []
            tokens.append(ch)
        elif ch.isalnum() or ch == "_":
            current.append(ch)
        else:
            if current:
                tokens.append("".join(current))
                current = []
    if current:
        tokens.append("".join(current))
    return [t.lower() for t in tokens if t]


# ---------------------------------------------------------------------------
# Searcher
# ---------------------------------------------------------------------------

class HyperMeshSearcher:
    """Search HyperMesh commands using a pre-built index."""

    # Display names for categories
    CATEGORY_NAMES = {
        "tcl_gui": "Tcl GUI Commands",
        "tcl_modify": "Tcl Modify Commands",
        "tcl_query": "Tcl Query Commands",
        "utility_menu": "Utility Menu Commands",
    }

    def __init__(self, index_path: str):
        with open(index_path, encoding="utf-8") as f:
            data = json.load(f)
        self.metadata = data.get("metadata", {})
        self.commands: list[dict] = data.get("commands", [])
        self.deprecated: list[dict] = data.get("deprecated", [])
        # Popular commands (manually curated for common use cases)
        self._popular = [
            "*createmark", "*deletemark", "hm_entityinfo",
            "hm_getcurrentview", "hm_modelinfo", "hm_getentityvalue",
            "*collectorcreate", "*propertycreate", "*materialcreate",
            "*systemcreate", "*loadcreate", "*spccreate",
            "*meshsize", "*meshqquality", "hm_windowtofile",
            "hm_marksearchmode", "*setvalue", "*getvalue",
        ]
        # Pre-compute lowercased keywords for each command
        for cmd in self.commands:
            cmd["_keywords_lower"] = [kw.lower() for kw in cmd.get("keywords", [])]

    def search(
        self,
        query: str,
        category: Optional[str] = None,
        entity_type: Optional[str] = None,
        top_n: int = 8,
    ) -> list[dict]:
        """Three-layer search: keyword -> fuzzy -> description match."""
        query_tokens = _tokenize(query)
        if not query_tokens:
            return []

        query_lower = query.lower()

        # Apply category filter
        candidates = self.commands
        if category:
            candidates = [c for c in candidates if c.get("category") == category]
        # Apply entity type filter
        if entity_type:
            candidates = [c for c in candidates if entity_type in c.get("entity_types", [])]

        # Layer 1: keyword match
        scored: list[tuple[int, dict]] = []
        for cmd in candidates:
            kw_lower = cmd["_keywords_lower"]
            # Count how many query tokens match keywords
            matched_tokens = 0
            for tok in query_tokens:
                for kw in kw_lower:
                    if tok in kw or kw in tok:
                        matched_tokens += 1
                        break
            # Also check if any keyword is a substring of the query
            for kw in kw_lower:
                if kw in query_lower or query_lower in kw:
                    matched_tokens += 1
                    break
            if matched_tokens > 0:
                # Score: more matched tokens = higher; also boost by name match
                name_lower = cmd.get("name", "").lower().lstrip("*_")
                name_bonus = 2 if name_lower and name_lower in query_lower else 0
                scored.append((matched_tokens + name_bonus, cmd))
        scored.sort(key=lambda x: (-x[0], x[1].get("name", "")))
        results = [cmd for _, cmd in scored]

        # Layer 2: fuzzy fallback on name + shortdesc + description + syntax
        if len(results) < top_n:
            already = {id(c) for c in results}
            for cmd in candidates:
                if id(cmd) in already:
                    continue
                searchable = (
                    cmd.get("name", "") + " "
                    + cmd.get("shortdesc", "") + " "
                    + cmd.get("description", "") + " "
                    + cmd.get("syntax", "")
                ).lower()
                if any(tok in searchable for tok in query_tokens):
                    results.append(cmd)

        # Layer 3: parameter/option name match
        if len(results) < top_n:
            already = {id(c) for c in results}
            for cmd in candidates:
                if id(cmd) in already:
                    continue
                param_text = " ".join(
                    p.get("name", "") for p in cmd.get("parameters", [])
                ).lower()
                opt_text = " ".join(
                    o.get("name", "") for o in cmd.get("options", [])
                ).lower()
                combined = param_text + " " + opt_text
                if any(tok in combined for tok in query_tokens):
                    results.append(cmd)

        # Trim to top_n
        results = results[:top_n]

        # Strip internal fields
        clean = []
        for cmd in results:
            clean.append({k: v for k, v in cmd.items() if not k.startswith("_")})
        return clean

    def get_by_name(self, name: str) -> dict | None:
        """Get a single command by exact name match."""
        name_stripped = name.strip().lstrip("*").lstrip("_")
        for cmd in self.commands:
            cmd_name = cmd.get("name", "").lstrip("*").lstrip("_")
            if cmd_name.lower() == name_stripped.lower():
                return {k: v for k, v in cmd.items() if not k.startswith("_")}
        return None

    def list_commands(self, category: Optional[str] = None) -> list[dict]:
        """List all commands, optionally filtered by category."""
        commands = self.commands
        if category:
            commands = [c for c in commands if c.get("category") == category]
        # Return only summary fields
        result = []
        for cmd in commands:
            result.append({
                "name": cmd.get("name", ""),
                "shortdesc": cmd.get("shortdesc", ""),
                "category": cmd.get("category", ""),
                "type": cmd.get("type", ""),
            })
        return result

    def get_related(self, name: str) -> list[dict]:
        """Get related commands for a given command."""
        cmd = self.get_by_name(name)
        if not cmd:
            return []
        related_names = cmd.get("related", [])
        # Also find commands that list this command as related
        result = []
        seen = set()
        for rn in related_names:
            for c in self.commands:
                cn = c.get("name", "").lstrip("*_")
                if cn.lower() == rn.lower().lstrip("*_") and rn.lower() not in seen:
                    result.append({
                        "name": c.get("name", ""),
                        "shortdesc": c.get("shortdesc", ""),
                    })
                    seen.add(rn.lower())
        return result

    def get_deprecated(self, name: str) -> dict | None:
        """Get deprecated command mapping: old -> new."""
        name_stripped = name.strip().lstrip("*").lstrip("_").lower()
        for d in self.deprecated:
            if d.get("old", "").lower().lstrip("*_") == name_stripped:
                return d
        return None

    def browse(self, letter_range: str = "a-z", category: Optional[str] = None,
               limit: int = 50) -> list[dict]:
        """Browse commands by letter range."""
        # Parse letter range like "a-c" or "a-z"
        if "-" in letter_range:
            parts = letter_range.split("-")
            start_char = parts[0].lower().strip()
            end_char = parts[1].lower().strip() if len(parts) > 1 else start_char
        else:
            start_char = letter_range.lower().strip()
            end_char = start_char

        results = []
        for cmd in self.commands:
            if category and cmd.get("category") != category:
                continue
            name = cmd.get("name", "").lstrip("*_")
            first_char = name[0].lower() if name else ""
            if start_char <= first_char <= end_char:
                results.append({
                    "name": cmd.get("name", ""),
                    "shortdesc": cmd.get("shortdesc", ""),
                    "category": cmd.get("category", ""),
                })
        results.sort(key=lambda x: x["name"].lower())
        return results[:limit]

    def get_popular(self) -> list[dict]:
        """Get popular/commonly used commands."""
        result = []
        for name in self._popular:
            cmd = self.get_by_name(name)
            if cmd:
                result.append({
                    "name": cmd.get("name", ""),
                    "shortdesc": cmd.get("shortdesc", ""),
                    "syntax": cmd.get("syntax", ""),
                    "category": cmd.get("category", ""),
                })
        return result


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def _format_result(cmd: dict) -> str:
    """Format a single search result as markdown."""
    lines = [f"### `{cmd['name']}`"]
    lines.append(f"**Type:** {cmd.get('type', 'N/A')}")
    lines.append(f"**Category:** {cmd.get('category', 'N/A')}")
    lines.append("")

    shortdesc = cmd.get("shortdesc", "")
    if shortdesc:
        lines.append(shortdesc)
        lines.append("")

    syntax = cmd.get("syntax", "")
    if syntax:
        lines.append(f"**Syntax:** `{syntax}`")
        lines.append("")

    description = cmd.get("description", "")
    if description:
        lines.append("**Description:**")
        lines.append(description)
        lines.append("")

    params = cmd.get("parameters", [])
    if params:
        lines.append("**Parameters:**")
        for p in params:
            req = "required" if p.get("required", True) else "optional"
            extra = ""
            if p.get("type"):
                extra += f" type={p['type']}"
            if p.get("default"):
                extra += f" default={p['default']}"
            lines.append(f"- `{p['name']}` ({req}{extra}): {p.get('desc', '')}")
        lines.append("")

    options = cmd.get("options", [])
    if options:
        lines.append("**Options:**")
        for o in options:
            lines.append(f"- `{o['name']}`: {o.get('desc', '')}")
        lines.append("")

    examples = cmd.get("examples", "")
    if examples:
        lines.append("**Examples:**")
        lines.append("```tcl")
        lines.append(examples)
        lines.append("```")
        lines.append("")

    errors = cmd.get("errors", "")
    if errors:
        lines.append(f"**Errors:** {errors}")

    related = cmd.get("related", [])
    if related:
        lines.append(f"**Related Commands:** {', '.join(related[:10])}")

    entity_types = cmd.get("entity_types", [])
    if entity_types:
        lines.append(f"**Entity Types:** {', '.join(entity_types)}")

    return "\n".join(lines)


def _format_list_item(cmd: dict, index: int) -> str:
    """Format a single list item."""
    cat_name = HyperMeshSearcher.CATEGORY_NAMES.get(
        cmd.get("category", ""), cmd.get("category", "")
    )
    return f"{index}. **`{cmd['name']}`** — {cmd.get('shortdesc', '')}\n   Type: {cat_name}"


# ---------------------------------------------------------------------------
# MCP Server
# ---------------------------------------------------------------------------

# Default paths
_PKG_DIR = Path(__file__).resolve().parent
_INDEX_PATH = str(_PKG_DIR / "hypermesh_index.json")

# Allow override via environment variable
_INDEX_PATH = os.environ.get("HYPERMESH_INDEX_PATH", _INDEX_PATH)

# MCP server instance
mcp = FastMCP("hypermesh-mcp")

# Module-level searcher (initialized lazily)
_searcher: Optional[HyperMeshSearcher] = None


def _get_searcher() -> HyperMeshSearcher:
    global _searcher
    if _searcher is None:
        if not os.path.exists(_INDEX_PATH):
            raise FileNotFoundError(
                f"Index file not found: {_INDEX_PATH}\n"
                f"Run: python -m tools.generate_index"
            )
        _searcher = HyperMeshSearcher(_INDEX_PATH)
    return _searcher


@mcp.tool()
def search_hypermesh_command(
    query: str,
    category: Optional[str] = None,
    entity_type: Optional[str] = None,
    top_n: int = 8,
) -> str:
    """Search HyperMesh Tcl command documentation.

    Supports Chinese and English keywords. Returns command syntax,
    description, parameters, options, and examples.

    Args:
        query: Search query (supports Chinese and English keywords)
        category: Filter by category: "tcl_gui", "tcl_modify", "tcl_query", "utility_menu"
        entity_type: Filter by entity type: "nodes", "elements", "comps", "surfaces", etc.
        top_n: Maximum number of results (default 8)
    """
    searcher = _get_searcher()
    results = searcher.search(query, category=category, entity_type=entity_type, top_n=top_n)

    if not results:
        return f"No results found for query: `{query}`"

    header = f"## HyperMesh Command Search Results for `{query}`\n"
    parts = [header]
    for i, cmd in enumerate(results, 1):
        parts.append(f"---\n\n**{i}. {cmd['name']}**\n")
        parts.append(_format_result(cmd))
        parts.append("")

    return "\n".join(parts)


@mcp.tool()
def get_hypermesh_command(name: str) -> str:
    """Get full documentation for a specific HyperMesh command.

    Args:
        name: Command name (e.g. "hm_arcball", "*createmark", "createmark")
    """
    searcher = _get_searcher()
    cmd = searcher.get_by_name(name)

    if not cmd:
        # Try a search as fallback
        results = searcher.search(name, top_n=1)
        if results:
            cmd = results[0]
        else:
            return f"Command not found: `{name}`"

    return _format_result(cmd)


@mcp.tool()
def list_hypermesh_commands(category: Optional[str] = None) -> str:
    """List all HyperMesh commands, optionally filtered by category.

    Args:
        category: Filter by category: "tcl_gui", "tcl_modify", "tcl_query", "utility_menu"
    """
    searcher = _get_searcher()

    if category:
        valid = ", ".join(HyperMeshSearcher.CATEGORY_NAMES.keys())
        if category not in HyperMeshSearcher.CATEGORY_NAMES:
            return f"Invalid category: `{category}`. Valid categories: {valid}"

    commands = searcher.list_commands(category=category)

    if not commands:
        return "No commands found."

    header = "## HyperMesh Command List\n"
    if category:
        cat_name = HyperMeshSearcher.CATEGORY_NAMES.get(category, category)
        header += f"**Category:** {cat_name} ({len(commands)} commands)\n\n"
    else:
        header += f"**Total:** {len(commands)} commands\n\n"

    parts = [header]
    for i, cmd in enumerate(commands, 1):
        parts.append(_format_list_item(cmd, i))
        parts.append("")

    return "\n".join(parts)


@mcp.tool()
def search_by_entity_type(
    entity_type: str,
    query: str = "",
    top_n: int = 10,
) -> str:
    """Search commands filtered by entity type (nodes, elements, comps, etc.).

    Args:
        entity_type: Entity type to filter by (nodes, elements, comps, surfaces, solids, systems, materials, properties, marks, etc.)
        query: Additional search query (optional)
        top_n: Maximum number of results
    """
    searcher = _get_searcher()
    results = searcher.search(query or entity_type, entity_type=entity_type, top_n=top_n)

    if not results:
        return f"No commands found for entity type: `{entity_type}`"

    header = f"## Commands for Entity Type: `{entity_type}`\n"
    parts = [header]
    for i, cmd in enumerate(results, 1):
        parts.append(f"---\n\n**{i}. {cmd['name']}**\n")
        parts.append(_format_result(cmd))
        parts.append("")

    return "\n".join(parts)


@mcp.tool()
def get_related_commands(name: str) -> str:
    """Get related/recommended commands for a given command.

    Args:
        name: Command name (e.g. "hm_arcball", "*createmark")
    """
    searcher = _get_searcher()
    related = searcher.get_related(name)

    if not related:
        cmd = searcher.get_by_name(name)
        if cmd:
            return f"Command `{name}` has no related links in documentation."
        return f"Command not found: `{name}`"

    header = f"## Related Commands for `{name}`\n"
    parts = [header]
    for i, r in enumerate(related, 1):
        parts.append(f"{i}. **`{r['name']}`** — {r.get('shortdesc', '')}")
    return "\n".join(parts)


@mcp.tool()
def get_deprecated_command(name: str) -> str:
    """Check if a command is deprecated and find its replacement.

    Args:
        name: Command name to check (e.g. "hm_callcardpanel")
    """
    searcher = _get_searcher()
    mapping = searcher.get_deprecated(name)

    if not mapping:
        return f"Command `{name}` is not in the deprecated list (it may still be valid)."

    old = mapping.get("old", name)
    new_cmds = mapping.get("new", [])
    header = f"## Deprecated Command: `{old}`\n"
    parts = [header]
    parts.append(f"**Status:** Deprecated\n")
    parts.append(f"**Replacement:** {', '.join(new_cmds)}\n")
    return "\n".join(parts)


@mcp.tool()
def batch_search(queries: list[str], top_n: int = 3) -> str:
    """Search multiple queries at once, returning deduplicated results.

    Args:
        queries: List of search queries (supports Chinese and English)
        top_n: Maximum results per query
    """
    searcher = _get_searcher()
    seen = set()
    all_results = []

    for q in queries:
        results = searcher.search(q, top_n=top_n)
        for cmd in results:
            key = cmd.get("name", "").lower()
            if key and key not in seen:
                seen.add(key)
                all_results.append((q, cmd))

    if not all_results:
        return f"No results found for queries: {queries}"

    parts = [f"## Batch Search Results for {len(queries)} queries\n"]
    for q, cmd in all_results:
        parts.append(f"---\n\n**Matched query:** `{q}` → **{cmd['name']}**")
        parts.append(_format_result(cmd))
        parts.append("")

    return "\n".join(parts)


@mcp.tool()
def generate_script_template(scenario: str) -> str:
    """Generate a Tcl script template based on a scenario description.

    Searches for relevant commands and assembles a script skeleton.

    Args:
        scenario: Natural language description of the task
                  (e.g. "create mark and delete elements", "query all node IDs")
    """
    searcher = _get_searcher()
    results = searcher.search(scenario, top_n=5)

    if not results:
        return f"No commands found for scenario: `{scenario}`"

    parts = [f"## Tcl Script Template for: `{scenario}`\n"]
    parts.append(f"Found {len(results)} relevant commands:\n")

    # Build script skeleton
    parts.append("```tcl")
    parts.append("# HyperMesh Tcl Script")
    parts.append(f"# Scenario: {scenario}")
    parts.append("# Auto-generated command references:")
    for i, cmd in enumerate(results, 1):
        parts.append(f"#   {i}. {cmd['name']} - {cmd.get('shortdesc', '')}")
    parts.append("")
    parts.append("# --- Script Body ---")
    parts.append("")

    # Add command syntax as comments for each result
    for cmd in results:
        syntax = cmd.get("syntax", "")
        if syntax:
            parts.append(f"# {cmd['name']}: {syntax}")
            examples = cmd.get("examples", "")
            if examples:
                parts.append(f"# Example: {examples.split(chr(10))[0]}")
            parts.append("")

    parts.append("# TODO: Implement your logic here")
    parts.append("```")

    return "\n".join(parts)


@mcp.tool()
def browse_commands(
    letter_range: str = "a-z",
    category: Optional[str] = None,
    limit: int = 50,
) -> str:
    """Browse commands by letter range.

    Args:
        letter_range: Letter range like "a-c", "m-z", "a-z"
        category: Filter by category: "tcl_gui", "tcl_modify", "tcl_query"
        limit: Maximum results (default 50)
    """
    searcher = _get_searcher()
    commands = searcher.browse(letter_range=letter_range, category=category, limit=limit)

    if not commands:
        return f"No commands found in range: {letter_range}"

    header = f"## Commands in range `{letter_range}`"
    if category:
        cat_name = HyperMeshSearcher.CATEGORY_NAMES.get(category, category)
        header += f" ({cat_name})"
    header += f" — {len(commands)} found\n\n"

    parts = [header]
    for i, cmd in enumerate(commands, 1):
        parts.append(f"{i}. **`{cmd['name']}`** — {cmd.get('shortdesc', '')}")
    return "\n".join(parts)


@mcp.tool()
def get_popular_commands() -> str:
    """Get a list of popular/commonly used HyperMesh commands."""
    searcher = _get_searcher()
    commands = searcher.get_popular()

    if not commands:
        return "No popular commands found."

    header = f"## Popular HyperMesh Commands ({len(commands)})\n\n"
    parts = [header]
    for i, cmd in enumerate(commands, 1):
        parts.append(f"{i}. **`{cmd['name']}`** — {cmd.get('shortdesc', '')}")
        parts.append(f"   Syntax: `{cmd.get('syntax', '')}`")
        parts.append("")

    return "\n".join(parts)


@mcp.tool()
def execute_tcl(
    command: str,
    host: str = "127.0.0.1",
    port: int = 47883,
) -> str:
    """Execute a Tcl command in a running HyperMesh instance via TCP.

    Requires HyperMesh to be running with a listener script loaded:
        source "path/to/hm_listener.tcl"  (in HyperMesh Tcl Console)

    Args:
        command: Tcl command to execute (e.g. "hm_entityinfo entity 1")
        host: HyperMesh listener host (default 127.0.0.1)
        port: HyperMesh listener port (default 47883)
    """
    try:
        from tools.execute_client import HyperMeshExecutor
        executor = HyperMeshExecutor(host=host, port=port)
        result = executor.execute(command)
        executor.close()
        return result
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def get_command_route(
    query: str,
    top_n: int = 3,
) -> str:
    """Search verified command routes (sequences of commands for common tasks).

    Returns command sequences for modeling tasks like "create shell plate",
    "apply constraint", "create material", etc.

    Args:
        query: Search query (supports Chinese and English)
        top_n: Maximum number of routes to return
    """
    if not _ROUTES:
        return "No command routes available."

    query_tokens = _tokenize(query)
    query_lower = query.lower()
    scored = []
    for route in _ROUTES:
        text = f"{route.get('name', '')} {route.get('description', '')} {' '.join(route.get('keywords', []))}".lower()
        matched = sum(1 for tok in query_tokens if tok in text)
        if route.get("id", "").lower() in query_lower or route.get("name", "").lower() in query_lower:
            matched += 3
        if matched > 0:
            scored.append((matched, route))
    scored.sort(key=lambda x: (-x[0], x[1].get("id", "")))
    results = [r for _, r in scored[:top_n]]

    if not results:
        return f"No routes found for query: `{query}`"

    parts = [f"## Command Routes for `{query}`\n"]
    for i, route in enumerate(results, 1):
        parts.append(f"---\n\n**{i}. {route.get('name', '')}**\n")
        parts.append(f"**ID:** `{route.get('id', '')}`\n")
        parts.append(f"**Description:** {route.get('description', '')}\n")
        parts.append(f"**Commands:**\n")
        for j, cmd in enumerate(route.get("commands", []), 1):
            parts.append(f"  {j}. `{cmd}`")
        notes = route.get("notes", "")
        if notes:
            parts.append(f"\n**Notes:** {notes}")
        parts.append("")

    return "\n".join(parts)


@mcp.tool()
def get_model_status(
    host: str = "127.0.0.1",
    port: int = 47883,
) -> str:
    """Query current model status from a running HyperMesh instance.

    Returns entity counts (nodes, elements, components, materials, etc.).

    Args:
        host: HyperMesh listener host (default 127.0.0.1)
        port: HyperMesh listener port (default 47883)
    """
    try:
        from tools.execute_client import HyperMeshExecutor
        executor = HyperMeshExecutor(host=host, port=port)
        if not executor.connect():
            return "ERROR: Cannot connect to HyperMesh. Is it running with a listener loaded?"

        # Query model status
        commands = [
            "set node_count [llength [hm_entityinfo entity nodes]]",
            "set elem_count [llength [hm_entityinfo entity elements]]",
            "set comp_count [llength [hm_entityinfo entity comps]]",
            "set mat_count [llength [hm_entityinfo entity materials]]",
            "set prop_count [llength [hm_entityinfo entity properties]]",
            "set sys_count [llength [hm_entityinfo entity systems]]",
            "puts \"NODES=$node_count\"",
            "puts \"ELEMENTS=$elem_count\"",
            "puts \"COMPS=$comp_count\"",
            "puts \"MATERIALS=$mat_count\"",
            "puts \"PROPERTIES=$prop_count\"",
            "puts \"SYSTEMS=$sys_count\"",
        ]
        results = []
        for cmd in commands:
            results.append(executor.execute(cmd))
        executor.close()

        # Parse results
        status = {}
        for r in results:
            if "=" in r:
                key, val = r.strip().split("=", 1)
                status[key] = val.strip()

        if not status:
            return "Could not parse model status. Raw results:\n" + "\n".join(results[:6])

        parts = ["## HyperMesh Model Status\n"]
        labels = {
            "NODES": "Nodes", "ELEMENTS": "Elements", "COMPS": "Components",
            "MATERIALS": "Materials", "PROPERTIES": "Properties", "SYSTEMS": "Coordinate Systems",
        }
        for key, label in labels.items():
            if key in status:
                parts.append(f"- **{label}:** {status[key]}")
        return "\n".join(parts)
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    """Entry point for the MCP server.

    Usage:
        hypermesh-mcp          Start the MCP server (stdio transport)
    """
    mcp.run()


if __name__ == "__main__":
    main()
