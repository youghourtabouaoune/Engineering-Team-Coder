import gradio as gr
import sys
import io
import threading
import queue
import re
import time
import html
from engineering_team.tools.sandbox_tools import SANDBOX_DIR
from engineering_team import preview
from engineering_team.tools.checklist_tools import checklist_markdown, reset_checklist

DEFAULT_REQUIREMENTS = """\
A simple account management system for a trading simulation platform.
The system should allow users to create an account, deposit funds, and withdraw funds.
The system should allow users to record that they have bought or sold shares, providing a quantity.
The system should calculate the total value of the user's portfolio, and the profit or loss from the initial deposit.
The system should be able to report the holdings of the user at any point in time.
The system should be able to report the profit or loss of the user at any point in time.
The system should be able to list the transactions that the user has made over time.
The system should prevent the user from withdrawing funds that would leave them with a negative balance,
or from buying more shares than they can afford, or selling shares that they don't have.
The system has access to a function get_share_price(symbol) which returns the current price of a share,
and includes a test implementation that returns fixed prices for AAPL, TSLA, GOOGL.\
"""

EXAMPLES = [
    [DEFAULT_REQUIREMENTS],
    ["A to-do list manager. Users can add tasks with a title, priority (low/medium/high) "
     "and optional due date, mark tasks as done, delete tasks, and filter tasks by status or priority. "
     "The system should report how many tasks are overdue."],
    ["A library lending system. Librarians can add books (title, author, ISBN, copies). "
     "Members can borrow and return books; a member may hold at most 3 books at a time "
     "and cannot borrow a book with no copies left. The system lists each member's loans "
     "and all overdue loans (loan period 14 days)."],
]

# Pipeline stages, in order. `role` must match the agent role in config/agents.yaml.
STAGES = [
    {"role": "Engineering Lead", "icon": "📐", "title": "Design", "desc": "Plans modules & APIs"},
    {"role": "Backend Engineer", "icon": "⚙️", "title": "Backend", "desc": "Writes the Python logic"},
    {"role": "Frontend Engineer", "icon": "🎨", "title": "Frontend", "desc": "Builds the Gradio UI"},
    {"role": "Test Engineer", "icon": "🧪", "title": "Tests", "desc": "Writes & runs unit tests"},
    {"role": "QA Engineer", "icon": "🔍", "title": "QA", "desc": "Checks every requirement"},
]


def strip_ansi(text: str) -> str:
    """Remove ANSI escape codes so the log stays readable in Gradio."""
    return re.sub(r'\x1b\[[0-9;]*[mGKHF]', '', text)


def read_sandbox_files() -> dict:
    """Return a dict of filename → content for all readable sandbox files."""
    files = {}
    if not SANDBOX_DIR.exists():
        return files
    for path in sorted(SANDBOX_DIR.iterdir()):
        if path.suffix in ('.py', '.md', '.txt') and path.is_file():
            try:
                files[path.name] = path.read_text(encoding='utf-8')
            except Exception:
                pass
    return files


def sandbox_file_paths() -> list[str]:
    """Paths of the generated files, for the download panel."""
    if not SANDBOX_DIR.exists():
        return []
    return [
        str(p) for p in sorted(SANDBOX_DIR.iterdir())
        if p.is_file() and p.suffix in ('.py', '.md', '.txt')
    ]


# ── Rendering helpers ─────────────────────────────────────────────────────────

def current_stage(log: str) -> int:
    """Index of the latest agent mentioned in the log, or -1 if none yet."""
    best, best_pos = -1, -1
    for i, stage in enumerate(STAGES):
        pos = log.rfind(stage["role"])
        if pos > best_pos:
            best, best_pos = i, pos
    return best


def render_pipeline(active: int, state: str = "running") -> str:
    """
    state: "idle" (nothing started), "running" (stage `active` in progress),
    "done" (all finished), "error" (stage `active` failed).
    """
    cards = []
    for i, stage in enumerate(STAGES):
        if state == "idle":
            status, badge = "idle", "Waiting"
        elif state == "done" or i < active:
            status, badge = "done", "✓ Done"
        elif i == active:
            status, badge = ("error", "✕ Failed") if state == "error" else ("active", "Working…")
        else:
            status, badge = "idle", "Waiting"
        cards.append(
            f'<div class="stage {status}">'
            f'<div class="stage-icon">{stage["icon"]}</div>'
            f'<div class="stage-body"><div class="stage-title">{stage["title"]}</div>'
            f'<div class="stage-desc">{stage["desc"]}</div></div>'
            f'<div class="stage-badge">{badge}</div></div>'
        )
        if i < len(STAGES) - 1:
            done_link = state == "done" or i < active
            cards.append(f'<div class="stage-link {"done" if done_link else ""}"></div>')
    return f'<div class="pipeline">{"".join(cards)}</div>'


def render_status(text: str, kind: str = "info", elapsed: float | None = None) -> str:
    timer = f'<span class="timer">⏱ {int(elapsed // 60):02d}:{int(elapsed % 60):02d}</span>' if elapsed is not None else ""
    return f'<div class="status {kind}"><span class="dot"></span><span>{text}</span>{timer}</div>'


def render_preview(ok: bool | None, message: str) -> str:
    """ok=True → embed the running app; False → show the error; None → placeholder."""
    if ok:
        # Cache-buster so the iframe reloads after a restart.
        src = f"{preview.PREVIEW_URL}/?t={int(time.time())}"
        return (
            f'<div class="preview-bar"><span class="dot live"></span>'
            f'<span>Live — running in an isolated container (no internet)</span>'
            f'<a href="{src}" target="_blank" rel="noopener">Open in new tab ↗</a></div>'
            f'<iframe class="preview-frame" src="{src}"></iframe>'
        )
    if ok is False:
        return (
            '<div class="preview-empty error"><div class="big">⚠️</div>'
            '<b>The app could not start</b>'
            f'<pre>{html.escape(message)}</pre></div>'
        )
    return f'<div class="preview-empty"><div class="big">🖥️</div>{html.escape(message)}</div>'


def render_qa(checklist: str, report: str | None = None) -> str:
    """QA tab content: the live checklist, plus the final report once the QA task is done."""
    out = f"### 📋 Requirements checklist\n\n{checklist}"
    if report:
        out += f"\n\n---\n\n{report}"
    return out


def launch_preview():
    yield render_preview(None, "Starting the app in its sandbox… (this takes a few seconds)")
    ok, msg = preview.start_preview()
    yield render_preview(ok, msg)


def stop_preview_ui():
    preview.stop_preview()
    return render_preview(None, "App stopped. Press ▶ Launch app to start it again.")


# ── Crew runner ───────────────────────────────────────────────────────────────

def run_crew(requirements: str):
    """
    Generator — runs the EngineeringTeam crew in a background thread and
    streams its stdout/stderr output to Gradio in real time.
    After completion, populates the output tabs with the generated files.
    """
    from engineering_team.crew import EngineeringTeam
    from engineering_team.tools.sandbox_tools import reset_sandbox

    if not requirements or not requirements.strip():
        yield (
            render_pipeline(-1, "idle"),
            render_status("Please describe what you want to build first.", "error"),
            gr.update(), gr.update(), gr.update(), gr.update(), gr.update(), gr.update(),
            gr.update(interactive=True), gr.update(), gr.update(),
        )
        return

    output_queue: queue.Queue = queue.Queue()
    errors: list[str] = []
    results: list = []

    class Capture(io.TextIOBase):
        def write(self, text):
            clean = strip_ansi(text)
            if clean.strip():
                output_queue.put(clean)
            return len(text)

        def flush(self):
            pass

    def worker():
        old_stdout, old_stderr = sys.stdout, sys.stderr
        capture = Capture()
        sys.stdout = capture
        sys.stderr = capture
        try:
            print("🧹 Preparing a fresh, isolated sandbox (Docker)…")
            preview.stop_preview()
            reset_checklist()
            reset_sandbox()
            print("🚀 Sandbox ready — starting the engineering team.")
            results.append(EngineeringTeam().crew().kickoff(inputs={"requirements": requirements}))
        except Exception as e:
            errors.append(str(e))
        finally:
            sys.stdout = old_stdout
            sys.stderr = old_stderr
            output_queue.put(None)  # sentinel — signals the generator to stop

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    start = time.time()

    log = ""
    keep = gr.update()  # leave result panels untouched while streaming

    def progress():
        stage = current_stage(log)
        if stage < 0:
            label = "Setting up the sandbox…"
        else:
            label = f'{STAGES[stage]["icon"]} {STAGES[stage]["role"]} is working…'
        return (
            render_pipeline(max(stage, 0)),
            render_status(label, "running", time.time() - start),
            log, keep, keep, keep, keep, keep,
            gr.update(interactive=False), keep,
            render_qa(checklist_markdown()),  # live checklist while the QA agent works
        )

    # Clear previous results as the run starts
    yield (
        render_pipeline(0),
        render_status("Setting up the sandbox…", "running", 0),
        "", "_Working on it…_", "", "", "_Working on it…_", None,
        gr.update(interactive=False), render_preview(None, "The live app will start automatically when the build finishes."),
        render_qa("_The QA engineer runs last; the checklist will appear here._"),
    )

    # Stream log lines while the crew is running
    while True:
        try:
            item = output_queue.get(timeout=0.5)
        except queue.Empty:
            yield progress()
            continue
        if item is None:
            break
        log += item + "\n"
        yield progress()

    elapsed = time.time() - start

    # Read what the agents wrote into the sandbox
    files = read_sandbox_files()

    # Design and test summary come straight from the task outputs, so they show
    # up no matter which folder the app was launched from.
    task_outputs = results[0].tasks_output if results else []
    design = task_outputs[0].raw if task_outputs else files.get("design.md", "_Not generated._")

    # Pick the first .py file that isn't the UI, a test, or a helper as the backend
    backend = next(
        (v for k, v in files.items()
         if k.endswith(".py") and k != "app.py" and not k.startswith(("_", "test"))),
        "# Not generated.",
    )
    frontend = files.get("app.py", "# Not generated.")
    # Look tasks up by name, not by position: adding a task must not shift the tabs.
    by_name = {t.name: t.raw for t in task_outputs}
    tests = by_name.get("test_task") or files.get("test_summary.md", "_Not generated._")
    qa_report = by_name.get("qa_task") or files.get("qa_report.md", "_Not generated._")
    qa = render_qa(checklist_markdown(), qa_report)

    if errors:
        log += f"\n\n❌ Error: {errors[0]}"
        pipeline = render_pipeline(max(current_stage(log), 0), "error")
        status = render_status(f"Build failed — {errors[0][:160]}", "error", elapsed)
    else:
        log += "\n\n✅ Build complete!"
        pipeline = render_pipeline(len(STAGES), "done")
        status = render_status(
            f"Build complete — {len(files)} files generated. Check the tabs below.",
            "success", elapsed,
        )

    paths = sandbox_file_paths() or None
    has_app = "app.py" in files and not errors

    yield (
        pipeline, status, log, design, backend, frontend, tests, paths,
        gr.update(interactive=not has_app),
        render_preview(None, "Starting the app in its sandbox…" if has_app
                       else "No app.py was generated, so there is nothing to preview."),
        qa,
    )

    # Auto-launch the generated UI so it shows up in the "Live app" tab.
    if has_app:
        ok, msg = preview.start_preview()
        yield (
            pipeline, status, log, keep, keep, keep, keep, keep,
            gr.update(interactive=True), render_preview(ok, msg), keep,
        )


# ── Gradio UI ──────────────────────────────────────────────────────────────────

THEME = gr.themes.Soft(
    primary_hue=gr.themes.colors.purple,
    secondary_hue=gr.themes.colors.sky,
    neutral_hue=gr.themes.colors.slate,
    font=[gr.themes.GoogleFont("Inter"), "ui-sans-serif", "system-ui", "sans-serif"],
    font_mono=[gr.themes.GoogleFont("JetBrains Mono"), "ui-monospace", "monospace"],
).set(
    button_primary_background_fill="linear-gradient(90deg, #753991, #209dd7)",
    button_primary_background_fill_hover="linear-gradient(90deg, #864aa2, #31aee8)",
    button_primary_text_color="#ffffff",
    block_radius="14px",
)

CSS = """
.gradio-container { max-width: 1280px !important; margin: auto; }

/* Hero */
.hero {
  border-radius: 20px; padding: 28px 32px; color: #fff; position: relative; overflow: hidden;
  background: linear-gradient(120deg, #753991 0%, #4b5fc0 55%, #209dd7 100%);
  box-shadow: 0 10px 30px rgba(117, 57, 145, .25);
}
.hero::after {
  content: ""; position: absolute; right: -60px; top: -60px; width: 240px; height: 240px;
  border-radius: 50%; background: radial-gradient(circle, rgba(236,173,10,.55), transparent 70%);
}
.hero h1 { margin: 0 0 6px; font-size: 2rem; font-weight: 800; letter-spacing: -.02em; color: #fff; }
.hero p { margin: 0; opacity: .92; font-size: 1.02rem; color: #fff; }
.hero .chips { margin-top: 14px; display: flex; gap: 8px; flex-wrap: wrap; }
.hero .chip {
  background: rgba(255,255,255,.16); border: 1px solid rgba(255,255,255,.28);
  padding: 4px 12px; border-radius: 999px; font-size: .82rem; backdrop-filter: blur(4px);
}

/* Pipeline */
.pipeline { display: flex; align-items: stretch; gap: 0; }
.stage {
  flex: 1; display: flex; flex-direction: column; gap: 6px; padding: 14px;
  border-radius: 14px; border: 1px solid var(--border-color-primary);
  background: var(--block-background-fill); transition: all .3s ease; min-width: 0;
}
.stage-icon { font-size: 1.6rem; }
.stage-title { font-weight: 700; color: var(--body-text-color); }
.stage-desc { font-size: .8rem; color: var(--body-text-color-subdued); }
.stage-badge {
  align-self: flex-start; font-size: .72rem; font-weight: 600; padding: 2px 10px;
  border-radius: 999px; background: var(--background-fill-secondary); color: var(--body-text-color-subdued);
}
.stage.active { border-color: #209dd7; box-shadow: 0 0 0 3px rgba(32,157,215,.18); }
.stage.active .stage-badge { background: #209dd7; color: #fff; animation: pulse 1.4s ease-in-out infinite; }
.stage.done { border-color: rgba(34,197,94,.55); }
.stage.done .stage-badge { background: #22c55e; color: #fff; }
.stage.error { border-color: #ef4444; }
.stage.error .stage-badge { background: #ef4444; color: #fff; }
.stage-link { width: 22px; align-self: center; height: 3px; background: var(--border-color-primary); }
.stage-link.done { background: #22c55e; }
@keyframes pulse { 0%,100% { opacity: 1 } 50% { opacity: .55 } }

/* Status bar */
.status {
  display: flex; align-items: center; gap: 10px; padding: 10px 16px; border-radius: 12px;
  font-weight: 500; border: 1px solid var(--border-color-primary); background: var(--block-background-fill);
  color: var(--body-text-color);
}
.status .dot { width: 10px; height: 10px; border-radius: 50%; background: #94a3b8; flex: none; }
.status.running .dot { background: #209dd7; animation: pulse 1s infinite; }
.status.success { border-color: rgba(34,197,94,.55); }
.status.success .dot { background: #22c55e; }
.status.error { border-color: #ef4444; }
.status.error .dot { background: #ef4444; }
.status .timer { margin-left: auto; font-family: var(--font-mono); opacity: .8; }

#log-box textarea { font-family: var(--font-mono); font-size: .78rem; line-height: 1.45; }
#results .tab-wrapper button { font-weight: 600; }
.footer-note { text-align: center; font-size: .8rem; color: var(--body-text-color-subdued); }

/* Live app preview */
.preview-bar {
  display: flex; align-items: center; gap: 10px; padding: 8px 14px; margin-bottom: 8px;
  border-radius: 10px; border: 1px solid rgba(34,197,94,.55); background: var(--block-background-fill);
  color: var(--body-text-color); font-size: .9rem;
}
.preview-bar a { margin-left: auto; color: #209dd7; font-weight: 600; text-decoration: none; }
.dot.live { width: 10px; height: 10px; border-radius: 50%; background: #22c55e; animation: pulse 1.4s infinite; }
.preview-frame {
  width: 100%; height: 760px; border: 1px solid var(--border-color-primary);
  border-radius: 14px; background: #fff;
}
.preview-empty {
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px;
  min-height: 280px; border: 2px dashed var(--border-color-primary); border-radius: 14px;
  color: var(--body-text-color-subdued); text-align: center; padding: 24px;
}
.preview-empty .big { font-size: 2.6rem; }
.preview-empty.error { border-color: #ef4444; }
.preview-empty pre {
  max-width: 100%; max-height: 320px; overflow: auto; text-align: left; font-size: .75rem;
  background: var(--background-fill-secondary); padding: 10px; border-radius: 8px; white-space: pre-wrap;
}

@media (max-width: 800px) {
  .pipeline { flex-direction: column; gap: 8px; }
  .stage-link { display: none; }
}
"""

HERO = """
<div class="hero">
  <h1>🛠️ Engineering Team Coder</h1>
  <p>Describe what you want to build — a team of AI agents will <b>design</b>, <b>code</b>,
  build a <b>UI</b> and <b>test</b> it for you.</p>
  <div class="chips">
    <span class="chip">📐 Engineering Lead</span>
    <span class="chip">⚙️ Backend Engineer</span>
    <span class="chip">🎨 Frontend Engineer</span>
    <span class="chip">🧪 Test Engineer</span>
    <span class="chip">🔒 Runs in an isolated Docker sandbox</span>
  </div>
</div>
"""

with gr.Blocks(title="Engineering Team Coder") as demo:

    gr.HTML(HERO)

    with gr.Row(equal_height=False):
        with gr.Column(scale=5):
            requirements_box = gr.Textbox(
                label="📝 Requirements",
                placeholder="Describe the system you want to build...",
                value=DEFAULT_REQUIREMENTS,
                lines=13,
                max_lines=24,
            )
            with gr.Row():
                clear_btn = gr.Button("Clear", variant="secondary", scale=1)
                run_btn = gr.Button("🚀 Build it", variant="primary", scale=3, size="lg")
            gr.Examples(
                examples=EXAMPLES,
                inputs=requirements_box,
                label="Try an example",
                example_labels=["📈 Trading accounts", "✅ To-do manager", "📚 Library lending"],
            )

        with gr.Column(scale=7):
            pipeline_html = gr.HTML(render_pipeline(-1, "idle"))
            status_html = gr.HTML(render_status("Ready — enter your requirements and press Build it."))
            with gr.Accordion("📜 Live agent log", open=True):
                log_box = gr.Textbox(
                    show_label=False,
                    lines=16,
                    max_lines=16,
                    autoscroll=True,
                    interactive=False,
                    elem_id="log-box",
                    placeholder="Agent activity will stream here…",
                )

    with gr.Tabs(elem_id="results"):
        with gr.Tab("📐 Design"):
            design_out = gr.Markdown(value="_Run the crew to see the design here._")
        with gr.Tab("⚙️ Backend"):
            backend_out = gr.Code(language="python", label="Backend module", lines=24)
        with gr.Tab("🖥️ Live app"):
            with gr.Row():
                launch_btn = gr.Button("▶ Launch app", variant="primary", scale=0, min_width=160)
                stop_btn = gr.Button("■ Stop", variant="stop", scale=0, min_width=110)
            preview_html = gr.HTML(render_preview(None, "Build something, then the app runs here."))
        with gr.Tab("🎨 Frontend"):
            frontend_out = gr.Code(language="python", label="app.py — Gradio UI", lines=24)
        with gr.Tab("🧪 Test results"):
            test_out = gr.Markdown(value="_Run the crew to see test results here._")
        with gr.Tab("🔍 QA report"):
            qa_out = gr.Markdown(value="_Run the crew to see the QA checklist and report here._")
        with gr.Tab("📦 Download"):
            files_out = gr.File(label="Generated files", file_count="multiple", interactive=False)

    gr.HTML('<p class="footer-note">Generated code runs only inside a locked-down Docker container '
            '(no network, read-only files). Review it before running it on your own machine.</p>')

    run_btn.click(
        fn=run_crew,
        inputs=requirements_box,
        outputs=[pipeline_html, status_html, log_box, design_out, backend_out,
                 frontend_out, test_out, files_out, run_btn, preview_html, qa_out],
    )
    launch_btn.click(launch_preview, outputs=preview_html)
    stop_btn.click(stop_preview_ui, outputs=preview_html)
    clear_btn.click(lambda: "", outputs=requirements_box)


def main():
    import atexit
    atexit.register(preview.stop_preview)  # don't leave the preview containers running
    demo.launch(theme=THEME, css=CSS, allowed_paths=[str(SANDBOX_DIR)])


if __name__ == "__main__":
    main()
