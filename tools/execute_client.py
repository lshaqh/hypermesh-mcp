"""TCP client for executing Tcl commands in a running HyperMesh instance.

HyperMesh exposes a Tcl listener socket (via a loaded .tcl script).
This module connects to that socket, sends Tcl commands, and returns results.

Usage in HyperMesh Tcl Console:
    source "path/to/hm_listener.tcl"
    # Listens on port 47883 by default

The listener script should accept one line of Tcl, execute it, and return
the result as a single line. See hm_listener.tcl for a reference.
"""

from __future__ import annotations

import socket
import time
from typing import Optional


class HyperMeshExecutor:
    """Execute Tcl commands in a running HyperMesh via TCP socket."""

    def __init__(self, host: str = "127.0.0.1", port: int = 47883,
                 timeout: float = 30.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self._connected = False

    def connect(self) -> bool:
        """Connect to the HyperMesh Tcl listener socket."""
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._sock.settimeout(self.timeout)
            self._sock.connect((self.host, self.port))
            self._connected = True
            return True
        except (ConnectionRefusedError, socket.timeout, OSError):
            self._connected = False
            return False

    def execute(self, tcl_command: str) -> str:
        """Send a Tcl command and return the result.

        Args:
            tcl_command: A single Tcl command to execute in HyperMesh.

        Returns:
            The result string from HyperMesh, or an error message.
        """
        if not self._connected:
            if not self.connect():
                return "ERROR: Cannot connect to HyperMesh listener. \
Is HyperMesh running with a listener script loaded? \
Run: source hm_listener.tcl in HyperMesh Tcl Console."

        try:
            # Send command (single line, terminated by newline)
            cmd = tcl_command.strip() + "\n"
            self._sock.sendall(cmd.encode("utf-8"))

            # Read response
            response = self._sock.recv(65536).decode("utf-8", errors="replace")
            return response.strip()
        except socket.timeout:
            return "ERROR: Timeout waiting for HyperMesh response."
        except OSError as e:
            self._connected = False
            return f"ERROR: Socket error: {e}"

    def execute_batch(self, commands: list[str]) -> list[str]:
        """Execute multiple Tcl commands, return results in order."""
        results = []
        for cmd in commands:
            results.append(self.execute(cmd))
        return results

    def close(self):
        """Close the connection."""
        if self._connected:
            try:
                self._sock.close()
            except OSError:
                pass
            self._connected = False

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *args):
        self.close()


import os
import subprocess
from pathlib import Path


def find_hypermesh_batch() -> str | None:
    """Find hmbatch.exe on this machine."""
    candidates = [
        r"F:\Program Files\Altair\2021\hwdesktop\hm\bin\win64\hmbatch.exe",
        r"F:\Program Files\Altair\2021\hwdesktop\hw\bin\win64\hmbatch.exe",
        r"C:\Program Files\Altair\2021\hwdesktop\hm\bin\win64\hmbatch.exe",
        r"C:\Program Files\Altair\2021\hwdesktop\hw\bin\win64\hmbatch.exe",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def run_hmbatch(script: str, hmbatch_path: str | None = None,
                model_path: str | None = None,
                timeout: int = 120) -> dict:
    """Execute a Tcl script via hmbatch.exe (batch mode).

    Key: ALTAIR_HOME must point to hwdesktop dir, not the year dir.
    Returns dict with success, returncode, stdout, stderr.
    """
    if hmbatch_path is None:
        hmbatch_path = find_hypermesh_batch()
    if not hmbatch_path or not os.path.exists(hmbatch_path):
        return {"success": False, "error": "hmbatch.exe not found"}

    # Write script to ASCII-only path near hmbatch
    exe = Path(hmbatch_path)
    altair_home = exe.parent.parent.parent.parent  # .../hwdesktop
    run_dir = os.path.join(str(altair_home), "hm_mcp_tcl")
    os.makedirs(run_dir, exist_ok=True)
    script_path = os.path.join(run_dir, f"mcp_{os.getpid()}.tcl")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(script)

    # Set up environment
    env = os.environ.copy()
    env["ALTAIR_HOME"] = str(altair_home)
    env["HW_ROOTDIR"] = str(altair_home)
    env["PATH"] = str(exe.parent) + ";" + env.get("PATH", "")
    tcl_lib = altair_home / "hw" / "tcl" / "tcl8.5.9" / "win64" / "lib" / "tcl8.5"
    if tcl_lib.exists():
        env["TCL_LIBRARY"] = str(tcl_lib)

    cmd = [hmbatch_path, "-noexit", "-tcl", script_path]
    if model_path:
        cmd.append(model_path)

    try:
        result = subprocess.run(
            cmd, cwd=run_dir, env=env,
            capture_output=True, text=True,
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return {
            "success": result.returncode == 0,
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    except subprocess.TimeoutExpired:
        return {"success": False, "error": f"Timeout after {timeout}s"}
