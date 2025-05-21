# Engineering Team Coder

This is a multi-agent system built with CrewAI that takes a set of software requirements and turns them into working, tested code — automatically.

The idea came from wanting to see how far you could push LLMs when you give each one a specific role and let them collaborate. Turns out, pretty far.

---

## What it does

You give the crew a plain-text description of what you want to build. The agents then split the work between themselves:

- **Engineering Lead** reads the requirements and produces a detailed design — module structure, class definitions, function signatures. No code, just the blueprint. It uses Context7 MCP to look up the latest API docs so the design is accurate.
- **Backend Engineer** takes the design and writes the Python backend. It runs the code in a sandbox to make sure it actually works before moving on.
- **Frontend Engineer** builds a Gradio UI on top of the backend. It also writes a quick validation script to confirm the UI constructs without errors.
- **Test Engineer** writes unit tests using Python's built-in `unittest` module, runs them, and fixes any bugs it finds in the backend until everything passes.

The whole thing runs sequentially — each agent picks up where the previous one left off.

---

## Example

The project ships with a demo use case: a trading account management system. Users can create accounts, deposit and withdraw funds, buy and sell shares, and check their portfolio value and profit/loss. The crew builds it end to end from a requirements string in `main.py`.

The finished code lands in the `sandbox/` folder:
- `trading_account.py` — the backend
- `app.py` — the Gradio UI
- `test_trading_account.py` — the unit tests
- `design.md` — the engineering lead's design doc
- `test_summary.md` — test results

---

## Setup

You need Python 3.10+ and `uv` installed.

```bash
# Install dependencies
crewai install

# Run the crew
crewai run
```

The agents use Ollama cloud models by default (`gemma4:31b-cloud` for backend/frontend/test, `kimi-k3.1-pro:cloud` for the lead). Make sure your `OLLAMA_API_KEY` is set in a `.env` file.

```
OPENAI_API_KEY=your_key_here
OLLAMA_API_KEY=your_key_here
```

---

## Project structure

```
src/engineering_team/
├── config/
│   ├── agents.yaml       # Agent roles, goals, and LLM assignments
│   └── tasks.yaml        # Task descriptions and expected outputs
├── tools/
│   ├── sandbox_tools.py  # Tools for writing/running code in the sandbox
│   └── custom_tools.py   # Additional utility tools
├── crew.py               # Crew definition wiring agents and tasks together
├── main.py               # Entry point with the requirements string
└── patch.py              # Compatibility patches

sandbox/                  # Generated output — code written by the agents
knowledge/                # User preferences passed to the crew as context
```

---

## How to change what gets built

Edit the `requirements` string at the top of `main.py`. That's the only thing you need to change. The agents figure out the rest.
