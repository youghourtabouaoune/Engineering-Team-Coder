# Engineering Team Coder

This is a multi-agent system built with CrewAI that takes a set of software requirements and turns them into working, tested code — automatically.

The idea came from wanting to see how far you could push LLMs when you give each one a specific role and let them collaborate. Turns out, pretty far.

---

## What it does

You give the crew a plain-text description of what you want to build. The agents then split the work between themselves:

- **Engineering Lead** reads the requirements and produces a detailed design — module structure, class definitions, function signatures. No code, just the blueprint. It uses Context7 MCP to look up the latest API docs when available, and never guesses APIs when it isn't.
- **Backend Engineer** takes the design and writes the Python backend. It runs the code in a sandbox to make sure it actually works before moving on.
- **Frontend Engineer** builds a Gradio UI on top of the backend. It checks that the UI constructs, then uses the **Check App Launches** tool to really start `app.py` and fixes it until it launches.
- **Test Engineer** writes unit tests using Python's built-in `unittest` module, runs them, and fixes any bugs it finds in the backend until everything passes.
- **QA Engineer** checks the finished system against the original requirements, end to end. It turns every requirement into a checklist item, writes an acceptance test that drives the app the way a user would, fixes small bugs, and writes a QA report with a ✅ / ❌ per requirement and a final verdict.

The whole thing runs sequentially — each agent picks up where the previous one left off.

---

## The web interface

```bash
uv run gradio_app
```

- **Live progress** — a 5-stage pipeline tracker (Design → Backend → Frontend → Tests → QA), a timer and the streaming agent log.
- **Result tabs** — design, backend code, frontend code, test results, QA report (with the checklist updating live) and file downloads.
- **🖥️ Live app** — the generated app starts automatically after a build and runs right inside the interface.

---

## Security: everything the agents write runs in Docker

Agent-written code never runs on your machine directly. Every script runs in a throwaway container with:

- **no network** (`--network none`) — no internet, no access to your LAN
- **read-only files** — the code is mounted `:ro`, the container filesystem is read-only
- **no root** — runs as user `nobody` (65534), all Linux capabilities dropped, `no-new-privileges`
- **limits** — 1 GB memory, 2 CPUs, 256 processes, 5-minute timeout
- **path guards** — the file tools only accept plain file names inside `sandbox/` (no `..`, no absolute paths) and can't modify `pyproject.toml` / `uv.lock`

The live preview runs the generated app on an *internal* Docker network (no internet) behind a small forwarder that is published on `127.0.0.1` only. Dependencies (gradio) are installed once per build, before any agent code exists — the only step with network access.

Still: review generated code before running it outside Docker.

---

## Example

The finished code of the latest build lands in the `sandbox/` folder — the backend module, `app.py` (the Gradio UI), the unit tests, `_validate.py` and the QA agent's `_acceptance.py`. The folder is wiped and rebuilt on every run.

The default requirements describe a trading account management system: users can create accounts, deposit and withdraw funds, buy and sell shares, and check their portfolio value and profit/loss. The web interface also has examples for a to-do manager and a library lending system.

---

## Setup

You need Python 3.10+, `uv`, and **Docker Desktop running**.

```bash
# Install dependencies
crewai install

# Run the crew from the command line
crewai run

# ...or use the web interface
uv run gradio_app
```

The first build pulls the `ghcr.io/astral-sh/uv:python3.13-bookworm-slim` image and installs gradio into a Docker volume, so it takes a little longer.

The agents use Ollama cloud models by default (`gpt-oss:120b-cloud` for the lead, `gemma4:31b-cloud` for the other engineers). Make sure your `OLLAMA_API_KEY` is set in a `.env` file.

```
OPENAI_API_KEY=your_key_here
OLLAMA_API_KEY=your_key_here
```

---

## Project structure

```
src/engineering_team/
├── config/
│   ├── agents.yaml          # Agent roles, goals, and LLM assignments
│   └── tasks.yaml           # Task descriptions and expected outputs
├── tools/
│   ├── sandbox_tools.py     # Write/read/run code in the Docker sandbox
│   ├── checklist_tools.py   # QA checklist: create, mark passed / failed
│   ├── app_launch_tool.py   # "Check App Launches": really starts app.py
│   └── custom_tools.py      # Additional utility tools
├── crew.py                  # Crew definition wiring agents and tasks together
├── gradio_app.py            # The web interface
├── preview.py               # Runs the generated app for the Live app tab
├── main.py                  # CLI entry point with the requirements string
└── patch.py                 # Compatibility patches

sandbox/                     # Generated output — code written by the agents
knowledge/                   # User preferences passed to the crew as context
```

---

## How to change what gets built

In the web interface, type your requirements and press **Build it**. From the command line, edit the `requirements` string at the top of `main.py`. The agents figure out the rest.
