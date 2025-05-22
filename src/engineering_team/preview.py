"""
Live preview of the generated Gradio app (sandbox/app.py).

Security layout:

    your browser ──► 127.0.0.1:PREVIEW_PORT ──► [proxy container] ──► [app container]
                     (localhost only)            fixed forwarder       agent-written code
                                                                       internal network:
                                                                       NO internet access

- The app container runs with the same hardening as the agents' code runner
  (non-root, read-only, no capabilities, CPU/memory/pid limits, files mounted :ro),
  but on an *internal* Docker network so it can't reach the internet or your LAN.
- Only the proxy container (which runs a fixed, 20-line forwarder written here,
  never agent code) is published, and only on 127.0.0.1 — not on your network.
"""
import subprocess
import time
import urllib.request

from engineering_team.tools.sandbox_tools import (
    DOCKER_IMAGE, SANDBOX_DIR, VENV_VOLUME,
)

PREVIEW_PORT = 7870
PREVIEW_URL = f"http://127.0.0.1:{PREVIEW_PORT}"
NETWORK = "engineering_team_preview_net"
APP_CONTAINER = "engineering_team_preview_app"
PROXY_CONTAINER = "engineering_team_preview_proxy"
APP_PORT = 7860

_HARDENING = [
    "--user", "65534:65534",
    "--read-only",
    "--tmpfs", "/tmp:rw,size=256m",
    "--cap-drop", "ALL",
    "--security-opt", "no-new-privileges",
    "--pids-limit", "256",
    "--memory", "1g", "--memory-swap", "1g",
    "--cpus", "2",
]

_PROXY_SCRIPT = f"""
import asyncio
async def pipe(r, w):
    try:
        while True:
            d = await r.read(65536)
            if not d: break
            w.write(d); await w.drain()
    except Exception: pass
    finally:
        try: w.close()
        except Exception: pass
async def handle(cr, cw):
    try: ur, uw = await asyncio.open_connection('{APP_CONTAINER}', {APP_PORT})
    except Exception:
        cw.close(); return
    await asyncio.gather(pipe(cr, uw), pipe(ur, cw))
async def main():
    s = await asyncio.start_server(handle, '0.0.0.0', 8000)
    async with s: await s.serve_forever()
asyncio.run(main())
"""


def _docker(*args: str, check: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=check,
    )


def _ensure_network() -> None:
    if _docker("network", "inspect", NETWORK).returncode != 0:
        _docker("network", "create", "--internal", NETWORK, check=True)


def stop_preview() -> None:
    """Remove the preview containers (no-op if they aren't running)."""
    _docker("rm", "-f", PROXY_CONTAINER, APP_CONTAINER)


def _app_running() -> bool:
    r = _docker("inspect", "-f", "{{.State.Running}}", APP_CONTAINER)
    return r.returncode == 0 and r.stdout.strip() == "true"


def app_logs(tail: int = 60) -> str:
    r = _docker("logs", "--tail", str(tail), APP_CONTAINER)
    return (r.stdout + r.stderr).strip()


def start_preview(timeout: int = 90) -> tuple[bool, str]:
    """
    Start sandbox/app.py in an isolated container and wait until it answers.
    Returns (ok, message).
    """
    if not (SANDBOX_DIR / "app.py").is_file():
        return False, "No app.py in the sandbox yet. Run a build first."

    stop_preview()
    try:
        _ensure_network()
        # 1) The generated app: internal network only (no internet).
        _docker(
            "run", "-d", "--name", APP_CONTAINER,
            "--network", NETWORK,
            *_HARDENING,
            "-v", f"{SANDBOX_DIR}:/workspace:ro",
            "-v", f"{VENV_VOLUME}:/opt/venv:ro",
            "-e", "HOME=/tmp",
            "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-e", "MPLCONFIGDIR=/tmp",
            "-e", "GRADIO_ANALYTICS_ENABLED=False",
            "-e", "GRADIO_SERVER_NAME=0.0.0.0",
            "-e", f"GRADIO_SERVER_PORT={APP_PORT}",
            "-e", "GRADIO_TEMP_DIR=/tmp/gradio",
            "-w", "/workspace",
            DOCKER_IMAGE,
            "/opt/venv/bin/python", "app.py",
            check=True,
        )
        # 2) The forwarder: published on localhost only, then attached to the internal network.
        _docker(
            "run", "-d", "--name", PROXY_CONTAINER,
            *_HARDENING,
            "-p", f"127.0.0.1:{PREVIEW_PORT}:8000",
            DOCKER_IMAGE,
            "python", "-c", _PROXY_SCRIPT,
            check=True,
        )
        _docker("network", "connect", NETWORK, PROXY_CONTAINER, check=True)
    except subprocess.CalledProcessError as e:
        stop_preview()
        return False, f"Docker failed to start the preview:\n{e.stderr or e}"

    # 3) Wait for the app to answer through the proxy.
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not _app_running():
            logs = app_logs()
            stop_preview()
            return False, f"app.py crashed while starting:\n\n{logs or '(no output)'}"
        try:
            with urllib.request.urlopen(PREVIEW_URL, timeout=3) as r:
                if r.status < 500:
                    return True, f"Running at {PREVIEW_URL}"
        except Exception:
            pass
        time.sleep(1.5)

    logs = app_logs()
    stop_preview()
    return False, (
        f"app.py didn't answer within {timeout}s. It may not call demo.launch(), "
        f"or it hard-codes a different port.\n\n{logs or '(no output)'}"
    )
