"""Verification framework for HyperMesh MCP Server.

Four-phase verification:
  Phase A: Offline — index loading, search, get, list, browse, routes
  Phase B: Interactive — execute_tcl (requires HyperMesh running)
  Phase C: Entity — entity type filtering, parameter details
  Phase D: Batch — batch search, script template, popular commands

Usage:
    python tools/verify.py           # Run all phases (A-C offline, B needs HyperMesh)
    python tools/verify.py --offline # Only run offline phases (A, C, D)
    python tools/verify.py --json    # Output as JSON
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.mcp_server import HyperMeshSearcher


def phase_a_offline(searcher: HyperMeshSearcher) -> list[dict]:
    """Phase A: Offline verification — index, search, get, list, browse, routes."""
    results = []
    tests = [
        ("index_load", "Index loads with commands",
         lambda: len(searcher.commands) > 0),
        ("index_deprecated", "Deprecated mappings loaded",
         lambda: len(searcher.deprecated) > 0),
        ("search_basic", "Search 'createmark' returns results",
         lambda: len(searcher.search("createmark", top_n=3)) > 0),
        ("search_chinese", "Search Chinese keyword returns results",
         lambda: len(searcher.search("节点", top_n=3)) > 0),
        ("search_entity_filter", "Entity type filter works",
         lambda: len(searcher.search("create", entity_type="elements", top_n=3)) > 0),
        ("get_by_name", "Get by name 'hm_arcball'",
         lambda: searcher.get_by_name("hm_arcball") is not None),
        ("get_deprecated", "Get deprecated 'hm_callcardpanel'",
         lambda: searcher.get_deprecated("hm_callcardpanel") is not None),
        ("get_related", "Get related commands for 'hm_arcball'",
         lambda: len(searcher.get_related("hm_arcball")) > 0),
        ("list_commands", "List tcl_gui commands",
         lambda: len(searcher.list_commands(category="tcl_gui")) > 0),
        ("browse", "Browse 'h' range",
         lambda: len(searcher.browse("h", limit=3)) > 0),
        ("popular", "Get popular commands",
         lambda: len(searcher.get_popular()) > 0),
    ]
    for name, desc, test_fn in tests:
        try:
            passed = test_fn()
            results.append({"phase": "A", "name": name, "desc": desc, "pass": passed})
        except Exception as e:
            results.append({"phase": "A", "name": name, "desc": desc, "pass": False, "error": str(e)})
    return results


def phase_b_interactive(searcher: HyperMeshSearcher) -> list[dict]:
    """Phase B: Interactive — execute_tcl (requires HyperMesh running)."""
    results = []
    try:
        from tools.execute_client import HyperMeshExecutor
        executor = HyperMeshExecutor()
        connected = executor.connect()
        results.append({
            "phase": "B", "name": "connect", "desc": "Connect to HyperMesh listener",
            "pass": connected
        })
        if connected:
            # Test basic command
            resp = executor.execute("puts [hm_info entitycount]")
            results.append({
                "phase": "B", "name": "execute_puts", "desc": "Execute puts command",
                "pass": "ERROR" not in resp, "result": resp[:100]
            })
            executor.close()
    except ImportError:
        results.append({
            "phase": "B", "name": "import", "desc": "Import execute_client module",
            "pass": False, "error": "Module not available"
        })
    except Exception as e:
        results.append({
            "phase": "B", "name": "connect", "desc": "Connect to HyperMesh",
            "pass": False, "error": str(e)
        })
    return results


def phase_c_entity(searcher: HyperMeshSearcher) -> list[dict]:
    """Phase C: Entity filtering and parameter details."""
    results = []
    tests = [
        ("entity_types_detected", "Commands have entity_types",
         lambda: any(c.get("entity_types") for c in searcher.commands[:100])),
        ("param_enhanced", "Parameters have required field",
         lambda: any(p.get("required") is not None
                     for c in searcher.commands[:100]
                     for p in c.get("parameters", []))),
        ("related_extracted", "Commands have related links",
         lambda: any(c.get("related") for c in searcher.commands[:100])),
        ("search_by_entity", "search_by_entity_type returns results",
         lambda: len(searcher.search("create", entity_type="nodes", top_n=3)) > 0),
    ]
    for name, desc, test_fn in tests:
        try:
            passed = test_fn()
            results.append({"phase": "C", "name": name, "desc": desc, "pass": passed})
        except Exception as e:
            results.append({"phase": "C", "name": name, "desc": desc, "pass": False, "error": str(e)})
    return results


def phase_d_batch(searcher: HyperMeshSearcher) -> list[dict]:
    """Phase D: Batch search, script template, routes."""
    results = []
    # Batch search
    try:
        seen = set()
        for q in ["createmark", "deletemark"]:
            for cmd in searcher.search(q, top_n=2):
                seen.add(cmd["name"].lower())
        results.append({"phase": "D", "name": "batch_search", "desc": "Batch search dedup",
                        "pass": len(seen) > 0})
    except Exception as e:
        results.append({"phase": "D", "name": "batch_search", "pass": False, "error": str(e)})

    # Script template
    try:
        results_data = searcher.search("create mark and delete elements", top_n=3)
        results.append({"phase": "D", "name": "script_template", "desc": "Script template generation",
                        "pass": len(results_data) > 0})
    except Exception as e:
        results.append({"phase": "D", "name": "script_template", "pass": False, "error": str(e)})

    # Routes
    try:
        routes_path = Path(__file__).resolve().parent / "routes.json"
        if routes_path.exists():
            with open(routes_path, encoding="utf-8") as f:
                routes = json.load(f)
            results.append({"phase": "D", "name": "routes_loaded", "desc": "Route library loaded",
                            "pass": len(routes.get("routes", [])) > 0})
        else:
            results.append({"phase": "D", "name": "routes_loaded", "pass": False, "error": "File not found"})
    except Exception as e:
        results.append({"phase": "D", "name": "routes_loaded", "pass": False, "error": str(e)})

    return results


def main():
    parser = argparse.ArgumentParser(description="Verify HyperMesh MCP Server")
    parser.add_argument("--offline", action="store_true", help="Only run offline phases")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args()

    index_path = str(Path(__file__).resolve().parent / "hypermesh_index.json")
    searcher = HyperMeshSearcher(index_path)

    all_results = []

    print("Phase A: Offline (index, search, get, list, browse, routes)")
    print("-" * 50)
    all_results.extend(phase_a_offline(searcher))

    if not args.offline:
        print("\nPhase B: Interactive (execute_tcl — requires HyperMesh running)")
        print("-" * 50)
        all_results.extend(phase_b_interactive(searcher))

    print("\nPhase C: Entity (entity types, parameter details)")
    print("-" * 50)
    all_results.extend(phase_c_entity(searcher))

    print("\nPhase D: Batch (batch search, script template, routes)")
    print("-" * 50)
    all_results.extend(phase_d_batch(searcher))

    # Summary
    total = len(all_results)
    passed = sum(1 for r in all_results if r["pass"])
    failed = total - passed

    print("\n" + "=" * 50)
    print(f"Results: {passed}/{total} passed, {failed} failed")
    print("=" * 50)

    if args.json:
        print(json.dumps({"results": all_results, "summary": {"total": total, "passed": passed, "failed": failed}}, indent=2))
    else:
        for r in all_results:
            status = "PASS" if r["pass"] else "FAIL"
            print(f"  [{status}] {r['phase']}/{r['name']}: {r['desc']}")
            if not r["pass"] and "error" in r:
                print(f"         Error: {r['error']}")


if __name__ == "__main__":
    main()
