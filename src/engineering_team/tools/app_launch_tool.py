"""
"Check App Launches" tool.

_validate.py only *builds* the Gradio Blocks; it never runs demo.launch(), so bad
launch() arguments (e.g. allow_flagging, enable_queue) slip through and the app
crashes for the user. This tool really runs `python app.py`, exactly as the
"Live app" tab does, in the same isolated container (no internet, read-only,
non-root), waits until the page answers, then stops it.
"""
from crewai.tools import tool

from engineering_team import preview

_MAX_LOG = 3000


@tool("Check App Launches")
def check_app_launches() -> str:
    """
    Really start app.py (`python app.py`) the way the user will, in an isolated
    container, wait until the web page answers, then stop it.
    Use this after writing or changing app.py: it catches errors that importing
    app.py does not, such as invalid arguments to demo.launch().
    If it reports a crash, fix app.py and call this tool again until it succeeds.

    Returns:
        "LAUNCH OK" plus the app's startup output (check it for warnings),
        or "LAUNCH FAILED" plus the traceback.
    """
    ok, msg = preview.start_preview(timeout=60)
    if ok:
        logs = preview.app_logs(tail=40)
        preview.stop_preview()
        return (
            "LAUNCH OK: app.py started and served its page.\n\n"
            f"--- startup output (fix any warnings too) ---\n{logs[-_MAX_LOG:] or '(empty)'}"
        )
    return f"LAUNCH FAILED: fix app.py and check again.\n\n{msg[-_MAX_LOG:]}"


def _never_cache(*_args, **_kwargs) -> bool:
    return False


check_app_launches.cache_function = _never_cache
