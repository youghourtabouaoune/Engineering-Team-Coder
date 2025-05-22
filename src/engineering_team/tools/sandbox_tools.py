from crewai.tools import tool
from pathlib import Path
import re
import shutil
import subprocess


SANDBOX_DIR = Path(__file__).parents[3] / "sandbox"
SANDBOX_DIR.mkdir(parents=True, exist_ok=True)

DOCKER_IMAGE = "ghcr.io/astral-sh/uv:python3.13-bookworm-slim"
# Linux venv lives in a Docker volume, never in the Windows-mounted sandbox.
VENV_VOLUME = "engineering_team_venv"
UV_CACHE_VOLUME = "engineering_team_uv_cache"
RUN_TIMEOUT = 300

# Only plain filenames in the sandbox root: no folders, no "..", no absolute paths.
_SAFE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,99}$")


class SandboxPathError(ValueError):
    pass


def _safe_path(filename: str) -> Path:
    """Resolve a filename inside the sandbox, refusing anything that could escape it."""
    if not isinstance(filename, str) or not _SAFE_NAME.match(filename) or ".." in filename:
        raise SandboxPathError(
            f"Invalid filename {filename!r}: use a plain file name like 'module.py' "
            "(letters, digits, '_', '-', '.'; no folders)."
        )
    path = (SANDBOX_DIR / filename).resolve()
    if path.parent != SANDBOX_DIR.resolve():
        raise SandboxPathError(f"Invalid filename {filename!r}: outside the sandbox.")
    return path


def _install_sandbox_deps() -> None:
    """
    Install the sandbox project's dependencies into the Docker venv volume.
    This is the ONLY container that gets network access; it runs uv sync on the
    lock file we generated ourselves, before any agent-written code exists.
    """
    subprocess.run(
        [
            "docker", "run", "--rm",
            "-v", f"{SANDBOX_DIR}:/workspace:ro",
            "-v", f"{VENV_VOLUME}:/opt/venv",
            "-v", f"{UV_CACHE_VOLUME}:/root/.cache/uv",
            "-e", "UV_PROJECT_ENVIRONMENT=/opt/venv",
            "-e", "UV_LINK_MODE=copy",
            "-w", "/workspace",
            DOCKER_IMAGE,
            "uv", "sync", "--frozen", "--no-install-project",
        ],
        check=True,
        timeout=900,
    )


def reset_sandbox() -> None:
    """Wipe the sandbox, re-initialize it as a uv project with gradio, and pre-install deps."""
    # Empty the folder rather than deleting it: on Windows the folder itself can't be
    # removed while a terminal or editor has it open.
    SANDBOX_DIR.mkdir(parents=True, exist_ok=True)
    for item in SANDBOX_DIR.iterdir():
        if item.is_dir() and not item.is_symlink():
            shutil.rmtree(item)
        else:
            item.unlink()

    subprocess.run(["uv", "init", "--bare", "--no-workspace", "--python", "3.13"], cwd=SANDBOX_DIR, check=True)
    subprocess.run(["uv", "add", "--no-sync", "gradio"], cwd=SANDBOX_DIR, check=True)
    subprocess.run(["uv", "lock"], cwd=SANDBOX_DIR, check=True)  # container sync needs uv.lock
    _install_sandbox_deps()


@tool("List Sandbox Files")
def list_sandbox_files() -> str:
    """
    List the filenames currently in the sandbox directory.

    Returns:
        A newline-separated list of filenames, or a message if the
        sandbox is empty.
    """
    names = sorted(p.name for p in SANDBOX_DIR.iterdir() if p.is_file())
    return "\n".join(names) if names else "The sandbox is empty."


@tool("Read Sandbox File")
def read_sandbox_file(filename: str) -> str:
    """
    Read and return the text contents of a file in the sandbox directory.

    Args:
        filename: The name of the file to read (e.g. "solution.py").
    Returns:
        The file's contents, or a message if the file does not exist.
    """
    try:
        path = _safe_path(filename)
    except SandboxPathError as e:
        return str(e)
    if not path.is_file():
        return f"No such file in the sandbox: {filename}"
    return path.read_text(encoding="utf-8")


@tool("Write Sandbox File")
def write_sandbox_file(filename: str, content: str) -> str:
    """
    Write text to a file in the sandbox directory, replacing any existing
    file with the same name.

    Args:
        filename: The name of the file to write (e.g. "solution.py").
        content: The text content to write.
    Returns:
        A confirmation message.
    """
    try:
        path = _safe_path(filename)
    except SandboxPathError as e:
        return str(e)
    if path.name in ("pyproject.toml", "uv.lock"):
        return f"{filename} is managed by the system and cannot be modified."
    path.write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} characters to {filename}."


@tool("Run Sandbox Python File")
def run_sandbox_python(filename: str) -> str:
    """
    Execute a Python file from the sandbox directory inside an isolated,
    ephemeral Docker container (no network, read-only files, limited CPU/memory).
    Only the standard library and the pre-installed project dependencies
    (gradio) are available; nothing new can be installed.

    Returns the exit code, stdout, and stderr, clearly labeled. Note that
    Python's unittest module prints test results — including failures and
    tracebacks — to stderr by default, not stdout, so stderr is just as
    important as stdout for understanding what happened.

    Args:
        filename: The name of the Python file to run (e.g. "solution.py").
    Returns:
        A labeled block containing the exit code, stdout, and stderr.
    """
    try:
        path = _safe_path(filename)
    except SandboxPathError as e:
        return str(e)
    if not path.is_file() or path.suffix != ".py":
        return f"No such Python file in the sandbox: {filename}"

    try:
        result = subprocess.run(
            [
                "docker", "run", "--rm",
                # --- isolation ---
                "--network", "none",                 # no internet, no access to host/LAN
                "--user", "65534:65534",             # run as 'nobody', not root
                "--read-only",                       # container filesystem is read-only
                "--tmpfs", "/tmp:rw,size=256m",      # only scratch space is in-memory /tmp
                "--cap-drop", "ALL",                 # no Linux capabilities
                "--security-opt", "no-new-privileges",
                "--pids-limit", "256",               # no fork bombs
                "--memory", "1g", "--memory-swap", "1g",
                "--cpus", "2",
                # --- files: code and venv mounted read-only ---
                "-v", f"{SANDBOX_DIR}:/workspace:ro",
                "-v", f"{VENV_VOLUME}:/opt/venv:ro",
                "-e", "HOME=/tmp",
                "-e", "PYTHONDONTWRITEBYTECODE=1",
                "-e", "MPLCONFIGDIR=/tmp",
                "-e", "GRADIO_ANALYTICS_ENABLED=False",
                "-w", "/workspace",
                DOCKER_IMAGE,
                "/opt/venv/bin/python", filename,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=RUN_TIMEOUT,
        )
        return (
            f"Exit code: {result.returncode}\n\n"
            f"--- stdout ---\n{result.stdout or '(empty)'}\n\n"
            f"--- stderr ---\n{result.stderr or '(empty)'}"
        )
    except subprocess.TimeoutExpired as e:
        stdout = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr = e.stderr.decode(errors="replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        return (
            f"The script timed out after {RUN_TIMEOUT} seconds.\n\n"
            f"--- stdout so far ---\n{stdout or '(empty)'}\n\n"
            f"--- stderr so far ---\n{stderr or '(empty)'}"
        )


sandbox_tools = [list_sandbox_files, read_sandbox_file, write_sandbox_file, run_sandbox_python]


def _never_cache(*_args, **_kwargs) -> bool:
    return False


# Sandbox state changes between calls (files appear/change/run), so caching tool
# results would feed agents stale data. Opt out of CrewAI's default tool caching.
for _t in sandbox_tools:
    _t.cache_function = _never_cache
