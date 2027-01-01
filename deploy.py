"""One-click deployment script for HyperMesh MCP Server.

Detects HyperMesh installation, checks dependencies, and generates
MCP client configuration JSON.

Usage:
    python deploy.py              # Full deployment
    python deploy.py --dry-run   # Only show detection results
    python deploy.py --verify    # Also verify MCP server starts

Works on Windows with Altair HyperMesh installed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def find_hypermesh() -> dict:
    """Detect HyperMesh installation on this machine."""
    result = {"found": False, "path": None, "version": None, "exe": None}

    # 1. Environment variable
    alt_home = os.environ.get("ALTAIR_HOME")
    if alt_home and Path(alt_home).exists():
        result["found"] = True
        result["path"] = alt_home
        result["version"] = Path(alt_home).name
        result["exe"] = str(Path(alt_home) / "hwdesktop" / "win64" / "hmopengl.exe")
        return result

    # 2. Registry (Windows)
    if sys.platform == "win32":
        try:
            import winreg
            for reg_path in [
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Altair Engineering\HyperWorks"),
                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Altair Engineering\HyperWorks"),
            ]:
                try:
                    key = winreg.OpenKey(reg_path[0], reg_path[1])
                    install_dir, _ = winreg.QueryValueEx(key, "InstallLocation")
                    if install_dir and Path(install_dir).exists():
                        result["found"] = True
                        result["path"] = install_dir
                        result["version"] = Path(install_dir).name
                        result["exe"] = str(Path(install_dir) / "hwdesktop" / "win64" / "hmopengl.exe")
                        return result
                except (OSError, FileNotFoundError):
                    continue
        except ImportError:
            pass

    # 3. Common directory scan
    common_paths = [
        r"C:\Program Files\Altair",
        r"C:\Program Files (x86)\Altair",
        r"D:\Program Files\Altair",
        r"F:\Program Files\Altair",
    ]
    for base in common_paths:
        base_path = Path(base)
        if base_path.exists():
            for alt_dir in sorted(base_path.iterdir()):
                if alt_dir.is_dir() and "Altair" in alt_dir.name:
                    hm_dir = alt_dir / "hwdesktop" / "win64"
                    if hm_dir.exists():
                        result["found"] = True
                        result["path"] = str(alt_dir)
                        result["version"] = alt_dir.name
                        result["exe"] = str(hm_dir / "hmopengl.exe")
                        return result

    return result


def check_dependencies() -> dict:
    """Check Python dependencies."""
    deps = {"mcp": False, "bs4": False, "python": sys.version_info}
    try:
        import mcp
        deps["mcp"] = True
    except ImportError:
        pass
    try:
        import bs4
        deps["bs4"] = True
    except ImportError:
        pass
    return deps


def generate_config(repo_path: str, hypermesh: dict) -> dict:
    """Generate MCP client configuration JSON."""
    python_exe = sys.executable
    server_script = str(Path(repo_path) / "tools" / "mcp_server.py")

    config = {
        "mcpServers": {
            "hypermesh-mcp": {
                "command": python_exe,
                "args": [server_script],
                "env": {}
            }
        }
    }

    if hypermesh.get("found"):
        config["mcpServers"]["hypermesh-mcp"]["env"]["HYPERMESH_EXE"] = hypermesh.get("exe", "")
        config["mcpServers"]["hypermesh-mcp"]["env"]["HYPERMESH_HOME"] = hypermesh.get("path", "")

    return config


def main():
    parser = argparse.ArgumentParser(description="Deploy HyperMesh MCP Server")
    parser.add_argument("--dry-run", action="store_true", help="Only show results, don't write")
    parser.add_argument("--verify", action="store_true", help="Verify MCP server starts")
    args = parser.parse_args()

    repo_path = str(Path(__file__).resolve().parent)

    print("=" * 60)
    print("  HyperMesh MCP Server — Deployment")
    print("=" * 60)

    # 1. Check Python
    print("\n[1/4] Python Environment")
    print(f"  Python: {sys.executable}")
    print(f"  Version: {sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}")

    # 2. Check dependencies
    print("\n[2/4] Dependencies")
    deps = check_dependencies()
    print(f"  mcp:       {'OK' if deps['mcp'] else 'MISSING'}")
    print(f"  bs4:       {'OK' if deps['bs4'] else 'MISSING'}")
    if not deps["mcp"]:
        print("\n  Installing mcp...")
        subprocess.run([sys.executable, "-m", "pip", "install", "mcp<2"], check=True)
        deps["mcp"] = True
    if not deps["bs4"]:
        print("\n  Installing beautifulsoup4...")
        subprocess.run([sys.executable, "-m", "pip", "install", "beautifulsoup4"], check=True)
        deps["bs4"] = True

    # 3. Find HyperMesh
    print("\n[3/4] HyperMesh Detection")
    hm = find_hypermesh()
    if hm["found"]:
        print(f"  Found: {hm['path']}")
        print(f"  Version: {hm['version']}")
        print(f"  Executable: {hm['exe']}")
    else:
        print("  Not found (optional — MCP works without HyperMesh for doc search)")
        print("  Set ALTAIR_HOME env var or install Altair HyperWorks")

    # 4. Generate config
    print("\n[4/4] Configuration")
    config = generate_config(repo_path, hm)
    config_json = json.dumps(config, indent=2, ensure_ascii=False)
    print(f"\n{config_json}")

    if not args.dry_run:
        # Write config file
        config_path = Path(repo_path) / "mcp_config.json"
        with open(config_path, "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2, ensure_ascii=False)
        print(f"\n  Config written to: {config_path}")
        print("  Paste this JSON into TeleAgent Desktop → Tool Settings → MCP")

    # Verify
    if args.verify:
        print("\n[Verify] Testing MCP server startup...")
        try:
            server_script = str(Path(repo_path) / "tools" / "mcp_server.py")
            result = subprocess.run(
                [sys.executable, "-c",
                 "import sys; sys.path.insert(0, '" + repo_path + "'); "
                 "from tools.mcp_server import HyperMeshSearcher; "
                 "s = HyperMeshSearcher('" + str(Path(repo_path) / 'tools' / 'hypermesh_index.json') + "'); "
                 "print('OK:', len(s.commands), 'commands loaded')"],
                capture_output=True, text=True, timeout=10
            )
            if result.returncode == 0:
                print(f"  {result.stdout.strip()}")
            else:
                print(f"  FAILED: {result.stderr.strip()}")
        except Exception as e:
            print(f"  FAILED: {e}")

    print("\n" + "=" * 60)
    print("  Deployment complete!")
    print("  Next: Paste mcp_config.json into TeleAgent Tool Settings")
    print("=" * 60)


if __name__ == "__main__":
    main()
