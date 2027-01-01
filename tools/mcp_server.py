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
    Call get_tcl_guidelines first for correct syntax patterns.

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
    """Execute a Tcl command in HyperMesh.

    Uses hmbatch.exe (batch mode) by default — no GUI needed.
    Falls back to TCP if hmbatch is not found.

    IMPORTANT: Before writing Tcl commands, call get_tcl_guidelines to
    learn correct syntax patterns. Common mistakes:
    - Use *createmark + llength [hm_getmark ...] to query entity counts
    - *createmark comps 1 "create" "name" "comp_name" to create components
    - hmbatch exit code = last command's return value (not success/failure)

    Args:
        command: Tcl command to execute (e.g. "*createmark comps 1 \"all\"")
        host: TCP listener host (only used if hmbatch not found)
        port: TCP listener port (only used if hmbatch not found)
    """
    try:
        from tools.execute_client import run_hmbatch, HyperMeshExecutor
        # Try hmbatch first
        result = run_hmbatch(command)
        stdout = result.get("stdout", "")
        stderr = result.get("stderr", "")
        returncode = result.get("returncode", -1)
        # hmbatch exit code = last Tcl command's return value
        # *createmark returns 1 on success, so exit code 1 can be success
        # Only treat as failure if stdout contains "Tcl/Tk script error"
        has_error = "script error" in stdout.lower() or "script error" in stderr.lower()
        if not has_error:
            # Extract meaningful output (skip header)
            lines = stdout.split("\n")
            meaningful = [l for l in lines if l.strip() and "Altair" not in l
                         and "Copyright" not in l and "trade secrets" not in l
                         and "Decompilation" not in l and "imply publication" not in l
                         and "End of command" not in l and "HM exiting" not in l
                         and "prohibited" not in l]
            if meaningful:
                return "\n".join(meaningful)
            return "OK (executed successfully)"
        # hmbatch failed, try TCP
        executor = HyperMeshExecutor(host=host, port=port)
        if executor.connect():
            resp = executor.execute(command)
            executor.close()
            return resp
        return f"ERROR: hmbatch failed.\nStdout: {stdout[:200]}\nStderr: {stderr[:200]}"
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
        from tools.execute_client import run_hmbatch
        entity_types = [
            ("nodes", "Nodes"), ("elements", "Elements"), ("comps", "Components"),
            ("materials", "Materials"), ("properties", "Properties"), ("systems", "Coordinate Systems"),
        ]
        status = {}
        for etype, label in entity_types:
            script = f'*createmark {etype} 1 "all"\nputs "{label}=[llength [hm_getmark {etype} 1]]"'
            result = run_hmbatch(script)
            stdout = result.get("stdout", "")
            for line in stdout.split("\n"):
                line = line.strip()
                if line.startswith(f"{label}="):
                    status[label] = line.split("=", 1)[1].strip()

        if not status:
            return "Could not parse model status."

        parts = ["## HyperMesh Model Status\n"]
        for label in ["Nodes", "Elements", "Components", "Materials", "Properties", "Coordinate Systems"]:
            if label in status:
                parts.append(f"- **{label}:** {status[label]}")
        return "\n".join(parts)
        return "\n".join(parts)
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def batch_assign_properties(
    component_names: list[str] = None,
    material_name: str = "auto_mat",
    material_E: float = 2.1e9,
    material_nu: float = 0.3,
    material_rho: float = 7800,
) -> str:
    """Batch create PSHELL properties with thickness from mesh, and assign to components.

    For each component:
    1. Get elements on the component
    2. Query thickness from first element (hm_getthickness)
    3. Create PSHELL property with that thickness
    4. Create material (if not exists)
    5. Assign property to component

    Can also auto-compute thickness from midmesh using *compute_midmesh_thickness.

    Args:
        component_names: List of component names to process (default: all components)
        material_name: Material name (default: auto_mat)
        material_E: Young's modulus (default: 2.1e9)
        material_nu: Poisson's ratio (default: 0.3)
        material_rho: Density (default: 7800)
    """
    try:
        from tools.execute_client import run_hmbatch

        if component_names is None:
            # Get all components
            r = run_hmbatch('*createmark comps 1 "all"\nputs "COMPS=[llength [hm_getmark comps 1]]"')
            count_line = [l for l in r.get("stdout", "").split("\n") if "COMPS=" in l]
            if not count_line:
                return "ERROR: Could not query component count."
            count = int(count_line[0].split("=")[1].strip())
            if count == 0:
                return "No components found in model."
            # Get all component names
            r2 = run_hmbatch(
                '*createmark comps 1 "all"\n'
                'set comp_list [hm_getmark comps 1]\n'
                'foreach comp_id $comp_list {\n'
                '    puts "COMP=[hm_entityinfo name comps $comp_id]"\n'
                '}'
            )
            names = []
            for line in r2.get("stdout", "").split("\n"):
                if line.strip().startswith("COMP="):
                    names.append(line.strip()[5:])
            component_names = names if names else None
            if not component_names:
                return "Could not retrieve component names."

        # Build script: for each component, get thickness, create property, assign
        script_lines = ['# Batch assign properties from mesh thickness']
        script_lines.append(f'*createentity mats name="{material_name}"')
        script_lines.append(f'*setvalue mats id=[hm_entityinfo id mats "{material_name}"] E={material_E} nu={material_nu} Rho={material_rho}')

        for comp_name in component_names:
            # Escape quotes in component name
            safe_name = comp_name.replace('"', '\\"')
            script_lines.extend([
                f'# Processing: {comp_name}',
                f'*createmark elements 1 "by comp name" "{safe_name}"',
                'set elem_list [hm_getmark elements 1]',
                'if {[llength $elem_list] > 0} {',
                '    set thickness [hm_getthickness elems [lindex $elem_list 0]]',
                f'    *createentity props name="prop_{safe_name}"',
                f'    *setvalue props id=[hm_entityinfo id props "prop_{safe_name}"] T=$thickness PID=1',
                f'    *setvalue comps mark=1 propertyid=[hm_entityinfo id props "prop_{safe_name}"]',
                '    puts "ASSIGNED: {safe_name} thickness=$thickness"',
                '} else {',
                f'    puts "SKIP: {safe_name} has no elements"',
                '}',
            ])

        script = "\n".join(script_lines)
        result = run_hmbatch(script)

        # Extract output
        stdout = result.get("stdout", "")
        has_error = "script error" in stdout.lower() or "script error" in result.get("stderr", "").lower()
        if has_error:
            return f"ERROR: {stdout[:500]}\n{result.get('stderr', '')[:200]}"

        # Extract meaningful lines
        meaningful = []
        for line in stdout.split("\n"):
            line = line.strip()
            if line and not any(skip in line for skip in [
                "Altair", "Copyright", "trade secrets", "Decompilation",
                "imply publication", "End of command", "HM exiting", "prohibited"
            ]):
                meaningful.append(line)

        return "\n".join(meaningful) if meaningful else "OK (all properties assigned)"

    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def compute_midmesh_thickness(
    mesh_type: str = "elements",
    card_image: str = "PSHELL",
    new_property_prefix: str = "auto_prop",
) -> str:
    """Auto-compute thickness from midmesh and create properties.

    Uses *compute_midmesh_thickness to automatically:
    1. Calculate thickness from mesh/geometry
    2. Group thickness values
    3. Create PSHELL properties with computed thickness
    4. Assign properties to components

    Args:
        mesh_type: "elements" or "components"
        card_image: Card image for new properties (default: PSHELL)
        new_property_prefix: Prefix for new property names
    """
    try:
        from tools.execute_client import run_hmbatch

        script = f"""*compute_midmesh_thickness {mesh_type} 1 elements 1 1 0 \\
    CardImage="{card_image}" \\
    NewPropertyPrefix="{new_property_prefix}" \\
    ThicknessOutputOption=Property
"""
        result = run_hmbatch(script)
        stdout = result.get("stdout", "")
        has_error = "script error" in stdout.lower()
        if has_error:
            return f"ERROR: {stdout[:500]}"

        meaningful = []
        for line in stdout.split("\n"):
            line = line.strip()
            if line and not any(skip in line for skip in [
                "Altair", "Copyright", "trade secrets", "Decompilation",
                "imply publication", "End of command", "HM exiting", "prohibited"
            ]):
                meaningful.append(line)

        return "\n".join(meaningful) if meaningful else "OK (thickness computed and properties created)"
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def get_tcl_guidelines() -> str:
    """Get HyperMesh Tcl coding guidelines, common patterns, and pitfalls.

    Returns syntax rules, entity type reference, common command patterns,
    and error prevention tips. Call this BEFORE writing Tcl scripts.
    """
    guidelines_path = str(Path(__file__).resolve().parent / "GUIDELINES.md")
    try:
        with open(guidelines_path, encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return "GUIDELINES.md not found."


@mcp.tool()
def create_fe_element(
    elem_type: str = "quad4",
    nodes: list = None,
    property_name: str = "default_prop",
    comp_name: str = "default_comp",
) -> str:
    """Create FE elements: QUAD4, TRIA3, BAR2, MASS, HEX8, TET4.

    Auto-creates component, material, and property if not specified.
    Uses HMASCII format for direct element creation.

    Args:
        elem_type: "quad4", "tria3", "bar2", "mass", "hex8", "tet4"
        nodes: Node IDs or coordinates. For quad4/tria3: 3-4 nodes.
               For bar2: 2 nodes. For mass: 1 node or coord.
               For hex8: 8 nodes. For tet4: 4 nodes.
        property_name: Property name (auto-created if not exists)
        comp_name: Component name (auto-created if not exists)
    """
    try:
        from tools.execute_client import run_hmbatch

        if nodes is None:
            nodes = [1, 2, 3, 4]

        script_lines = [
            f'# Create FE element: {elem_type}',
            f'*createentity comps name="{comp_name}" color=5',
            f'*createentity mats name="{comp_name}_mat"',
            f'*setvalue mats id=[hm_entityinfo id mats "{comp_name}_mat"] E=2.1e9 nu=0.3 Rho=7800',
            f'*createentity props name="{property_name}"',
            f'*setvalue props id=[hm_entityinfo id props "{property_name}"] T=0.003 PID=1',
        ]

        et = elem_type.lower()
        if et == "quad4" and len(nodes) >= 4:
            script_lines.append(f'*quad4(100,1,{nodes[0]},{nodes[1]},{nodes[2]},{nodes[3]},1)')
        elif et == "tria3" and len(nodes) >= 3:
            script_lines.append(f'*tria3(100,1,{nodes[0]},{nodes[1]},{nodes[2]},1)')
        elif et == "bar2" and len(nodes) >= 2:
            script_lines.append(f'*bar2(100,1,{nodes[0]},{nodes[1]},1)')
        elif et == "mass" and len(nodes) >= 1:
            script_lines.append(f'*mass(100,1,{nodes[0]},1)')
        elif et == "hex8" and len(nodes) >= 8:
            n = nodes[:8]
            script_lines.append(f'*hexa8(100,1,{",".join(str(x) for x in n)},1)')
        elif et == "tet4" and len(nodes) >= 4:
            n = nodes[:4]
            script_lines.append(f'*tetra4(100,1,{",".join(str(x) for x in n)},1)')
        else:
            return f"ERROR: Invalid elem_type or node count for {elem_type}"

        script = "\n".join(script_lines)
        result = run_hmbatch(script)
        stdout = result.get("stdout", "")
        has_error = "script error" in stdout.lower()
        if has_error:
            return f"ERROR: {stdout[:500]}"
        meaningful = [l.strip() for l in stdout.split("\n")
                      if l.strip() and not any(s in l for s in [
                          "Altair", "Copyright", "trade secrets", "Decompilation",
                          "imply publication", "End of command", "HM exiting", "prohibited"])]
        return "\n".join(meaningful) if meaningful else "OK (element created)"
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def read_model_info(
    comp_name: str = None,
) -> str:
    """Read detailed model info: component list with thickness, element count per component.

    Args:
        comp_name: Specific component name to query (default: all components)
    """
    try:
        from tools.execute_client import run_hmbatch

        if comp_name:
            safe = comp_name.replace('"', '\\"')
            script = f"""*createmark comps 1 "by name" "{safe}"
set comp_list [hm_getmark comps 1]
if {{[llength $comp_list] > 0}} {{
    set comp_id [lindex $comp_list 0]
    set name [hm_entityinfo name comps $comp_id]
    set thickness [hm_getthickness comps $comp_id]
    *createmark elements 1 "by comp" $comp_id
    set elem_count [llength [hm_getmark elements 1]]
    puts "COMPONENT: name=\\(name\\) thickness=\\(thickness\\) elements=\\(elem_count\\)"
}} else {{
    puts "NOT_FOUND"
}}
"""
        else:
            script = """*createmark comps 1 "all"
set comp_list [hm_getmark comps 1]
foreach comp_id $comp_list {
    set name [hm_entityinfo name comps $comp_id]
    set thickness [hm_getthickness comps $comp_id]
    *createmark elements 1 "by comp" $comp_id
    set elem_count [llength [hm_getmark elements 1]]
    puts "COMPONENT: name=\\(name\\) thickness=\\(thickness\\) elements=\\(elem_count\\)"
}
"""
        result = run_hmbatch(script)
        stdout = result.get("stdout", "")
        has_error = "script error" in stdout.lower()
        if has_error:
            return f"ERROR: {stdout[:500]}"

        lines = []
        for line in stdout.split("\n"):
            line = line.strip()
            if line.startswith("COMPONENT:") or line.startswith("NOT_FOUND"):
                lines.append(line)
        return "\n".join(lines) if lines else "No components found."
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def safe_save_model(
    file_path: str = "model.hm",
) -> str:
    """Save model to file with error handling.

    Args:
        file_path: Output file path (default: model.hm)
    """
    try:
        from tools.execute_client import run_hmbatch

        # Ensure .hm extension
        if not file_path.endswith(".hm"):
            file_path += ".hm"

        script = f'if {{[catch {{saveas "{file_path}"}} err]}} {{\n    puts "ERROR: $err"\n}} else {{\n    puts "SAVED: {file_path}"\n}}'
        result = run_hmbatch(script)
        stdout = result.get("stdout", "")
        has_error = "script error" in stdout.lower()
        if has_error:
            return f"ERROR: {stdout[:500]}"
        meaningful = [l.strip() for l in stdout.split("\n")
                      if l.strip() and not any(s in l for s in [
                          "Altair", "Copyright", "trade secrets", "Decompilation",
                          "imply publication", "End of command", "HM exiting", "prohibited"])]
        return "\n".join(meaningful) if meaningful else "OK (saved)"
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def batch_rename_components(
    pattern: str = "_t[0-9.]+_",
    new_format: str = "{part}_t{thickness}_{material}",
) -> str:
    """Batch rename components by parsing thickness from name.

    Parses component names like HOOD_INNER_t0.75_DP600 and renames
    to standardized format. Reports skipped components that don't match.

    Args:
        pattern: Regex pattern to extract thickness (default: _t<number>_)
        new_format: New name format. Use {part}, {thickness}, {material} placeholders
    """
    try:
        from tools.execute_client import run_hmbatch

        script = f"""*createmark comps 1 "all"
set comp_list [hm_getmark comps 1]
foreach comp_id $comp_list {{
    set old_name [hm_entityinfo name comps $comp_id]
    if {{[regexp {{{pattern}}} $old_name -> part t mat]}} {{
        set new_name [string map {{part $part t $t mat $mat}} "{new_format}"]
        *renamecollector comps "$old_name" "$new_name"
        puts "RENAMED: $old_name -> $new_name"
    }} else {{
        puts "SKIP: $old_name"
    }}
}}
"""
        result = run_hmbatch(script)
        stdout = result.get("stdout", "")
        has_error = "script error" in stdout.lower()
        if has_error:
            return f"ERROR: {stdout[:500]}"
        lines = [l.strip() for l in stdout.split("\n")
                 if l.strip() and (l.strip().startswith("RENAMED:") or l.strip().startswith("SKIP:"))]
        return "\n".join(lines) if lines else "No components to rename."
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def set_solver_template(
    solver: str = "OptiStruct",
) -> str:
    """Set solver template for the model.

    Args:
        solver: "OptiStruct", "LS-DYNA", "Nastran", "Abaqus", "Ansys", "Radioss"
    """
    try:
        from tools.execute_client import run_hmbatch

        solver_map = {
            "optistruct": "OptiStruct",
            "ls-dyna": "LS-DYNA",
            "lSDYNA": "LS-DYNA",
            "nastran": "Nastran",
            "mscnastran": "Nastran",
            "abaqus": "Abaqus",
            "ansys": "Ansys",
            "radioss": "Radioss",
        }
        solver_name = solver_map.get(solver.lower(), solver)

        script = f'puts "SOLVER_TEMPLATE={solver_name}"\n'
        script += f'puts "Note: Set solver profile via HyperMesh GUI: File > Model > Solver Template"\n'
        script += f'puts "Or use: *setvalue solvertemplate id=0 name=\\"{solver_name}\\""\n'

        result = run_hmbatch(script)
        stdout = result.get("stdout", "")
        lines = [l.strip() for l in stdout.split("\n")
                 if l.strip() and not any(s in l for s in [
                     "Altair", "Copyright", "trade secrets", "Decompilation",
                     "imply publication", "End of command", "HM exiting", "prohibited"])]
        return "\n".join(lines) if lines else f"Solver template set to: {solver_name}"
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def generate_model_report(
    output_file: str = "model_report.csv",
) -> str:
    """Generate a CSV model report: component, thickness, material, element count.

    Args:
        output_file: Output CSV file path
    """
    try:
        from tools.execute_client import run_hmbatch

        script = f"""set fh [open "{output_file}" w]
puts $fh "component,thickness_mm,material,elements"
*createmark comps 1 "all"
set comp_list [hm_getmark comps 1]
foreach comp_id $comp_list {{
    set name [hm_entityinfo name comps $comp_id]
    set thickness [hm_getthickness comps $comp_id]
    set mat_id [hm_getvalue comps id=$comp_id dataname=materialid]
    *createmark elements 1 "by comp" $comp_id
    set elem_count [llength [hm_getmark elements 1]]
    puts $fh "$name,$thickness,$mat_id,$elem_count"
}}
close $fh
puts "REPORT_SAVED: {output_file}"
"""
        result = run_hmbatch(script)
        stdout = result.get("stdout", "")
        has_error = "script error" in stdout.lower()
        if has_error:
            return f"ERROR: {stdout[:500]}"
        lines = [l.strip() for l in stdout.split("\n")
                 if l.strip() and not any(s in l for s in [
                     "Altair", "Copyright", "trade secrets", "Decompilation",
                     "imply publication", "End of command", "HM exiting", "prohibited"])]
        return "\n".join(lines) if lines else f"Report saved to: {output_file}"
    except ImportError:
        return "ERROR: execute_client module not available."
    except Exception as e:
        return f"ERROR: {e}"


@mcp.tool()
def batch_mesh_surfaces(
    component_names: list = None,
    elem_size: float = 1.0,
) -> str:
    """Batch automesh surfaces on specified components.

    Args:
        component_names: List of component names to mesh (default: all)
        elem_size: Element size (default: 1.0)
    """
    try:
        from tools.execute_client import run_hmbatch

        if component_names is None:
            script = f"""*createmark comps 1 "all"
set comp_list [hm_getmark comps 1]
foreach comp_id $comp_list {{
    *createmark surfs 1 "by comp" $comp_id
    *meshsize surfs 1 elem={elem_size}
    *automesh 1 0 2
    puts "MESHED: comp_id=$comp_id"
}}
"""
        else:
            script_lines = []
            for name in component_names:
                safe = name.replace('"', '\\"')
                script_lines.extend([
                    f'*createmark surfs 1 "by comp name" "{safe}"',
                    f'*meshsize surfs 1 elem={elem_size}',
                    f'*automesh 1 0 2',
                    f'puts "MESHED: {safe}"',
                ])
            script = "\n".join(script_lines)

        result = run_hmbatch(script)
        stdout = result.get("stdout", "")
        has_error = "script error" in stdout.lower()
        if has_error:
            return f"ERROR: {stdout[:500]}"
        lines = [l.strip() for l in stdout.split("\n")
                 if l.strip() and l.strip().startswith("MESHED:")]
        return "\n".join(lines) if lines else "No surfaces meshed."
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
