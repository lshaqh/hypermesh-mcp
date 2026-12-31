"""Parse HyperMesh DITA/Oxygen WebHelp HTML documentation into structured command dicts.

Each command page (e.g. hm_arcball.htm, _createmark.htm) follows a DITA topic layout:

    <div id="wh_topic_body">
      <main><article>
        <h1 class="title topictitle1">command_name</h1>
        <p class="shortdesc">short description</p>
        <section class="section"><h2 class="title sectiontitle">Syntax</h2>...</section>
        <section class="section"><h2 class="title sectiontitle">Type</h2>...</section>
        <section class="section"><h2 class="title sectiontitle">Description</h2>...</section>
        <section class="section"><h2 class="title sectiontitle">Inputs</h2>
          <dl class="dl parml">
            <dt class="dt pt dlterm"><var>param_name</var></dt>
            <dd class="dd pd">param description</dd>
          </dl>
        </section>
        <section class="section"><h2 class="title sectiontitle">Examples</h2>...</section>
        <section class="section"><h2 class="title sectiontitle">Errors</h2>...</section>
      </article></main>
    </div>
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from bs4 import BeautifulSoup, Tag


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _clean_text(text: str) -> str:
    """Collapse whitespace and strip."""
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def _get_section(article: Tag, title_keyword: str) -> Optional[Tag]:
    """Find a <section class="section"> whose <h2> title contains *title_keyword*."""
    for section in article.find_all("section", class_="section"):
        h2 = section.find("h2", class_="title sectiontitle")
        if h2:
            title_text = _clean_text(h2.get_text())
            if title_keyword.lower() in title_text.lower():
                return section
    return None


def _get_shortdesc(article: Tag) -> str:
    """Extract the short description paragraph."""
    p = article.find("p", class_="shortdesc")
    if p:
        return _clean_text(p.get_text())
    return ""


def _get_title(article: Tag) -> str:
    """Extract the command name from <h1 class='title topictitle1'>."""
    h1 = article.find("h1", class_="title topictitle1")
    if h1:
        return _clean_text(h1.get_text())
    return ""


def _get_syntax(article: Tag) -> str:
    """Extract the full syntax line from the Syntax section."""
    section = _get_section(article, "Syntax")
    if not section:
        return ""
    # The syntax is in <span class="keyword cmdname"> followed by <var> elements
    cmdname_span = section.find("span", class_="keyword cmdname")
    parts = []
    if cmdname_span:
        parts.append(_clean_text(cmdname_span.get_text()))
    # Also grab any <var> elements in the syntax paragraph
    for var in section.find_all("var"):
        parts.append(_clean_text(var.get_text()))
    # Fallback: get all text from the section, but strip the section title
    if not parts:
        full_text = _clean_text(section.get_text())
        # Remove leading "Syntax" title word
        full_text = re.sub(r'^Syntax\s+', '', full_text)
        return full_text
    return " ".join(p for p in parts if p)


def _get_type(article: Tag) -> str:
    """Extract the command type (HyperMesh Tcl Modify Command, etc.)."""
    section = _get_section(article, "Type")
    if not section:
        # Infer from the page id or filename
        return ""
    p = section.find("p", class_="p")
    if p:
        return _clean_text(p.get_text())
    return _clean_text(section.get_text())


def _get_description(article: Tag) -> str:
    """Extract the Description section text."""
    section = _get_section(article, "Description")
    if not section:
        return ""
    paragraphs = []
    for p in section.find_all("p", class_="p"):
        text = _clean_text(p.get_text())
        if text:
            paragraphs.append(text)
    return "\n\n".join(paragraphs)


def _get_parameters(article: Tag) -> list[dict]:
    """Extract Inputs / Arguments / Parameters from definition lists.

    Enhanced to detect parameter type, default value, and required/optional.
    """
    params: list[dict] = []

    # Try multiple section title keywords
    for keyword in ("Inputs", "Arguments", "Parameters", "Input"):
        section = _get_section(article, keyword)
        if not section:
            continue
        # Find all <dl> definition lists in the section
        for dl in section.find_all("dl"):
            items = list(dl.children)
            i = 0
            while i < len(items):
                child = items[i]
                if isinstance(child, Tag) and child.name == "dt":
                    # Extract parameter name from <var> inside <dt>
                    var = child.find("var")
                    if var:
                        param_name = _clean_text(var.get_text())
                    else:
                        param_name = _clean_text(child.get_text())
                    # Check for type indicator in <dt> (e.g. <span class="keyword option">)
                    type_span = child.find("span", class_="keyword option")
                    param_type = _clean_text(type_span.get_text()) if type_span else ""
                    # Check for default value in description
                    param_desc = ""
                    j = i + 1
                    while j < len(items):
                        next_child = items[j]
                        if isinstance(next_child, Tag) and next_child.name == "dd":
                            param_desc = _clean_text(next_child.get_text())
                            i = j
                            break
                        j += 1
                    # Detect default value from description
                    default = ""
                    default_match = re.search(r"default[^:]*[:\s]+(.+?)(?:\.|,|$)", param_desc, re.IGNORECASE)
                    if default_match:
                        default = default_match.group(1).strip()
                    # Detect required vs optional from syntax (var wrapped in ?...?)
                    required = True
                    if "?" in param_name or "?" in param_desc:
                        required = False
                    params.append({
                        "name": param_name,
                        "desc": param_desc,
                        "type": param_type,
                        "default": default,
                        "required": required,
                    })
                i += 1
        if params:
            break  # Found parameters in this section

    return params


def _get_options(article: Tag) -> list[dict]:
    """Extract Supported Options from definition lists."""
    options: list[dict] = []
    section = _get_section(article, "Supported Options")
    if not section:
        return options
    for dl in section.find_all("dl"):
        items = list(dl.children)
        i = 0
        while i < len(items):
            child = items[i]
            if isinstance(child, Tag) and child.name == "dt":
                var = child.find("var")
                if var:
                    opt_name = _clean_text(var.get_text())
                else:
                    opt_name = _clean_text(child.get_text())
                opt_desc = ""
                j = i + 1
                while j < len(items):
                    next_child = items[j]
                    if isinstance(next_child, Tag) and next_child.name == "dd":
                        opt_desc = _clean_text(next_child.get_text())
                        i = j
                        break
                    j += 1
                if opt_name:
                    options.append({
                        "name": opt_name,
                        "desc": opt_desc,
                    })
            i += 1
    return options


def _get_examples(article: Tag) -> str:
    """Extract code examples from the Examples section."""
    section = _get_section(article, "Example")
    if not section:
        section = _get_section(article, "Examples")
    if not section:
        return ""
    examples = []
    for pre in section.find_all("pre"):
        code = pre.get_text().strip()
        if code:
            examples.append(code)
    # Also check for <code> blocks outside <pre>
    if not examples:
        for code in section.find_all("code"):
            text = code.get_text().strip()
            if text and text not in examples:
                examples.append(text)
    return "\n\n".join(examples)


def _get_errors(article: Tag) -> str:
    """Extract the Errors section text."""
    section = _get_section(article, "Errors")
    if not section:
        return ""
    paragraphs = []
    for p in section.find_all("p"):
        text = _clean_text(p.get_text())
        if text:
            paragraphs.append(text)
    return "\n\n".join(paragraphs)


def _get_related_links(raw_html: str) -> list[str]:
    """Extract related command names from the wh_related_links div.

    These links appear after </article></main> in a div.wh_related_links
    containing <a class="navheader_parent_path"> elements.
    """
    related: list[str] = []
    # Find the related links section in raw HTML
    start = raw_html.find('class=" wh_related_links "')
    if start == -1:
        start = raw_html.find('wh_related_links')
    if start == -1:
        return related
    # Extract the div content
    div_start = raw_html.rfind("<div", 0, start)
    if div_start == -1:
        return related
    # Find the closing </div> for this section (search forward)
    depth = 1
    pos = raw_html.find(">", div_start) + 1
    while depth > 0 and pos < len(raw_html):
        next_open = raw_html.find("<div", pos)
        next_close = raw_html.find("</div>", pos)
        if next_close == -1:
            break
        if next_open != -1 and next_open < next_close:
            depth += 1
            pos = next_open + 4
        else:
            depth -= 1
            pos = next_close + 6
    section_html = raw_html[div_start:pos]
    # Parse just this fragment
    soup = BeautifulSoup(section_html, "html.parser")
    for a in soup.find_all("a", class_="navheader_parent_path"):
        name = _clean_text(a.get_text())
        if name and name not in related:
            related.append(name)
    return related


# Entity types commonly operated on by HyperMesh commands
_ENTITY_TYPES = {
    "nodes": ["node", "nodes"],
    "elements": ["element", "elements", "elems"],
    "comps": ["comp", "comps", "component", "components"],
    "surfaces": ["surface", "surfaces"],
    "solids": ["solid", "solids"],
    "lines": ["line", "lines"],
    "points": ["point", "points"],
    "systems": ["system", "systems", "coordinate system"],
    "materials": ["material", "materials"],
    "properties": ["property", "properties", "props"],
    "marks": ["mark", "marks"],
    "collectors": ["collector", "collectors"],
    "spcs": ["spc", "spcs", "constraint", "constraints"],
    "loads": ["load", "loads"],
    "vectors": ["vector", "vectors"],
    "bolts": ["bolt", "bolts"],
    "connectors": ["connector", "connectors"],
    "cards": ["card", "cards"],
    "templates": ["template", "templates"],
    "models": ["model", "models"],
    "parts": ["part", "parts"],
    "assemblies": ["assembly", "assemblies"],
    "interfaces": ["interface", "interfaces"],
    "requests": ["request", "requests"],
    "outputs": ["output", "outputs"],
}


def _detect_entity_types(name: str, shortdesc: str, description: str,
                         parameters: list[dict], options: list[dict]) -> list[str]:
    """Detect which entity types a command operates on."""
    text = f"{name} {shortdesc} {description}".lower()
    for p in parameters:
        text += " " + p.get("name", "").lower()
    for o in options:
        text += " " + o.get("name", "").lower()
    found = []
    for entity, keywords in _ENTITY_TYPES.items():
        for kw in keywords:
            if kw in text:
                found.append(entity)
                break
    return found


def parse_deprecated_commands(html_path: str) -> list[dict]:
    """Parse a deprecated commands HTML file into a list of {old, new} mappings."""
    path = Path(html_path)
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        raw = f.read()
    start = raw.find("<article")
    if start == -1:
        return []
    end = raw.find("</article>", start)
    if end == -1:
        return []
    article_html = raw[start:end + len("</article>")]
    soup = BeautifulSoup(article_html, "html.parser")
    results = []
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        for row in rows:
            cells = row.find_all("td")
            if len(cells) >= 2:
                old_cmd = _clean_text(cells[0].get_text())
                new_cmd_text = _clean_text(cells[1].get_text())
                if old_cmd and new_cmd_text:
                    new_cmds = []
                    for a in cells[1].find_all("a"):
                        cmd = _clean_text(a.get_text())
                        if cmd and cmd not in new_cmds:
                            new_cmds.append(cmd)
                    if not new_cmds:
                        new_cmds = [new_cmd_text]
                    results.append({"old": old_cmd, "new": new_cmds})
    return results


def _infer_category(html_path: Path, cmd_type: str) -> str:
    """Infer the command category from the file path and type."""
    filename = html_path.stem.lower()
    # Commands starting with * are modify commands
    if filename.startswith("_"):
        # Files starting with _ are modify commands (e.g. _createmark.htm)
        return "tcl_modify"
    if filename.startswith("hm_"):
        return "tcl_gui"
    # Try to infer from type text
    type_lower = (cmd_type or "").lower()
    if "modify" in type_lower:
        return "tcl_modify"
    if "query" in type_lower:
        return "tcl_query"
    if "utility" in type_lower:
        return "utility_menu"
    if "gui" in type_lower:
        return "tcl_gui"
    # Default: check if it starts with hm_ or *
    if filename.startswith("hm_"):
        return "tcl_gui"
    return "tcl_modify"


# ---------------------------------------------------------------------------
# Main parsing functions
# ---------------------------------------------------------------------------

def parse_html_file(html_path: str) -> dict | None:
    """Parse one HyperMesh command HTML file into a structured dict.

    Args:
        html_path: Path to an HTML file (e.g. hm_arcball.htm, _createmark.htm).

    Returns:
        Dict with command metadata, or None if parsing failed.
    """
    path = Path(html_path)
    if not path.exists():
        return None

    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            raw = f.read()
    except Exception:
        return None

    # Fast pre-extraction: only parse the <article> fragment, not the whole page.
    # The navigation sidebar in these pages is huge (thousands of links).
    article_html = ""
    # Try to find <article ...> ... </article>
    start = raw.find("<article")
    if start != -1:
        end = raw.find("</article>", start)
        if end != -1:
            article_html = raw[start:end + len("</article>")]

    if not article_html:
        # Fallback: try to find the wh_topic_body div
        start = raw.find('id="wh_topic_body"')
        if start != -1:
            end = raw.find("</main>", start)
            if end != -1:
                article_html = raw[start:end + len("</main>")]

    if not article_html:
        return None

    soup = BeautifulSoup(article_html, "html.parser")
    article = soup.find("article", role="article")
    if not article:
        article = soup.find("article")
    if not article:
        return None

    # Extract fields
    name = _get_title(article)
    if not name:
        # Fallback: use filename
        name = path.stem.lstrip("_")

    shortdesc = _get_shortdesc(article)
    syntax = _get_syntax(article)
    cmd_type = _get_type(article)
    description = _get_description(article)
    parameters = _get_parameters(article)
    options = _get_options(article)
    examples = _get_examples(article)
    errors = _get_errors(article)
    related = _get_related_links(raw)
    entity_types = _detect_entity_types(name, shortdesc, description, parameters, options)

    # Infer category
    category = _infer_category(path, cmd_type)

    # If type is empty, infer from category
    if not cmd_type:
        type_map = {
            "tcl_gui": "HyperMesh Tcl GUI Command",
            "tcl_modify": "HyperMesh Tcl Modify Command",
            "tcl_query": "HyperMesh Tcl Query Command",
            "utility_menu": "HyperMesh Utility Menu Command",
        }
        cmd_type = type_map.get(category, "HyperMesh Tcl Command")

    return {
        "name": name,
        "shortdesc": shortdesc,
        "syntax": syntax,
        "type": cmd_type,
        "category": category,
        "description": description,
        "parameters": parameters,
        "options": options,
        "examples": examples,
        "errors": errors,
        "related": related,
        "entity_types": entity_types,
        "source_file": path.name,
    }


def parse_all_html(html_dir: str) -> list[dict]:
    """Parse all command HTML files in a directory.

    Args:
        html_dir: Path to directory containing HyperMesh command HTML files
                  (e.g. topics/reference/hm/).

    Returns:
        Combined list of command dicts from all HTML files.
    """
    dir_path = Path(html_dir)
    if not dir_path.exists():
        return []

    results = []
    # Parse all .htm files (both hm_*.htm and _*.htm patterns)
    for html_file in sorted(dir_path.glob("*.htm")):
        cmd = parse_html_file(str(html_file))
        if cmd and cmd["name"]:
            results.append(cmd)

    # Parse deprecated commands pages
    deprecated_files = [
        "deprecated_tcl_gui_commands.htm",
        "deprecated_tcl_modify_commands.htm",
        "deprecated_tcl_query_commands_r.htm",
    ]
    deprecated = []
    for df in deprecated_files:
        dp = dir_path / df
        if dp.exists():
            deprecated.extend(parse_deprecated_commands(str(dp)))

    return {"commands": results, "deprecated": deprecated}
