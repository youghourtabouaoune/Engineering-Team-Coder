"""
Checklist tools for the QA engineer.

This is the CrewAI version of the "create_checklist / mark_complete" tool-calling
loop from the notebook. The difference:

- In the notebook you wrote the JSON schemas by hand and ran the loop yourself
  (call the LLM -> run the tools it asked for -> send results back -> repeat).
- Here, @tool builds the JSON schema from the type hints + docstring, and the
  CrewAI agent runs the loop for you (limited by the agent's max_iter).

State lives in module-level lists, so call reset_checklist() before every run.
"""
from crewai.tools import tool

# One entry per checklist item. status is "todo", "pass" or "fail".
_items: list[dict] = []


def reset_checklist() -> None:
    """Clear the checklist (called at the start of every crew run)."""
    _items.clear()


def checklist_markdown() -> str:
    """The checklist as markdown — used by the tools' return value and by the Gradio UI."""
    if not _items:
        return "_No checklist yet._"
    icons = {"todo": "⬜", "pass": "✅", "fail": "❌"}
    lines = []
    for i, item in enumerate(_items, start=1):
        text = f"~~{item['text']}~~" if item["status"] == "pass" else item["text"]
        line = f"{icons[item['status']]} **#{i}** {text}"
        if item["notes"]:
            line += f"  \n  ↳ _{item['notes']}_"
        lines.append(line)
    done = sum(item["status"] != "todo" for item in _items)
    passed = sum(item["status"] == "pass" for item in _items)
    lines.append(f"\n**Progress:** {done}/{len(_items)} checked · {passed} passed")
    return "\n".join(lines)


def _report() -> str:
    report = checklist_markdown()
    print(f"\n📋 QA checklist\n{report}\n")  # shows up in the Gradio live log
    return report


def _set_status(index: int, status: str, notes: str) -> str:
    if index < 1 or index > len(_items):
        return f"No checklist item #{index}. Valid range: 1-{len(_items)}."
    _items[index - 1]["status"] = status
    _items[index - 1]["notes"] = notes
    return _report()


@tool("Create Checklist")
def create_checklist(descriptions: list[str]) -> str:
    """
    Add new items to the QA checklist and return the full checklist.
    Use one item per requirement, each written as something you can verify
    (e.g. "Withdrawing more than the balance is refused").

    Args:
        descriptions: The checklist items to add, one requirement per item.
    """
    for text in descriptions:
        _items.append({"text": str(text).strip(), "status": "todo", "notes": ""})
    return _report()


@tool("Mark Checklist Item Passed")
def mark_complete(index: int, completion_notes: str) -> str:
    """
    Mark the checklist item at the given position (starting from 1) as PASSED,
    after you have verified it by running code in the sandbox. Returns the full checklist.

    Args:
        index: The 1-based index of the checklist item.
        completion_notes: Short evidence of how you verified it (which check, what result).
    """
    return _set_status(index, "pass", completion_notes)


@tool("Mark Checklist Item Failed")
def mark_failed(index: int, failure_notes: str) -> str:
    """
    Mark the checklist item at the given position (starting from 1) as FAILED,
    when the requirement is not met and you could not fix it. Returns the full checklist.

    Args:
        index: The 1-based index of the checklist item.
        failure_notes: What is wrong and what still needs to be fixed.
    """
    return _set_status(index, "fail", failure_notes)


checklist_tools = [create_checklist, mark_complete, mark_failed]


def _never_cache(*_args, **_kwargs) -> bool:
    return False


# Same reason as the sandbox tools: the checklist changes between calls, so a
# cached result would show the agent an outdated list.
for _t in checklist_tools:
    _t.cache_function = _never_cache
