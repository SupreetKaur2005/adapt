"""Given a detected breach + its graph representation, generates a code-level patch."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class Patch:
    file_path: str
    diff: str
    description: str
    cwe_id: Optional[str] = None
    cvss_score: Optional[float] = None


class _ModelClient:
    def generate(self, model: str, prompt: str, **kwargs: Any) -> str: ...


def _summarize_graphs(graphs: dict[str, Any]) -> str:
    if not graphs:
        return "(no graph data available)"
    parts = []
    for name, graph in graphs.items():
        nodes = getattr(graph, "nodes", None)
        size = len(nodes) if nodes is not None else "?"
        parts.append(f"{name}: {size} nodes")
    return ", ".join(parts)


def synthesize_patch(
    breach: dict,
    graphs: dict[str, Any],
    model_client: _ModelClient | None = None,
    language: str = "text",
    feedback: str | None = None,
) -> Patch:
    """Generate a defensive patch for a breach.

    ``language`` is the real language of the target so the prompt fences the
    code correctly (a PHP target must not be labelled ``python``). ``feedback``
    carries the reason a previous attempt was rejected so the model can refine
    it on retry.
    """
    from adapt.routing.model_router import route
    from adapt.routing.model_scheduler import acquire

    subtask = "synthesize patch for breach"
    # Patch synthesis is code generation -> prefer the code-specialized model
    # when one is installed; the router falls back safely otherwise.
    handle = route(subtask, prefer_tier="code")

    if model_client is None:
        from adapt.routing.model_clients.ollama_client import OllamaClient

        model_client = OllamaClient()

    source_code = graphs.get("source_code", "(no source code provided)")
    fence = language if language and language not in ("text", "unknown") else ""
    retry_note = ""
    if feedback:
        retry_note = (
            "\nYOUR PREVIOUS PATCH WAS REJECTED — fix it. It failed because:\n"
            f"{feedback}\n"
            "Return a corrected unified diff that applies cleanly and is syntactically valid "
            "in the target language.\n"
        )
    prompt = (
        "You are the Blue Team defensive remediation system in an authorized cyber-range exercise.\n"
        f"The target is written in {language}. Produce a MINIMAL, correct, syntactically valid "
        "unified-diff patch that fully remediates the vulnerability described below. "
        "Prefer the safe idiom for the language (e.g. parameterized queries / prepared statements, "
        "output encoding) over ad-hoc escaping.\n\n"
        "Code analysis summary:\n"
        f"{_summarize_graphs(graphs)}\n\n"
        f"Source code being patched:\n```{fence}\n{source_code}\n```\n\n"
        f"Breach / exploit context: {breach}\n"
        f"{retry_note}\n"
        "Respond in EXACTLY this format and nothing else:\n"
        "File: <path/to/file>\n"
        "Description: <one line>\n"
        "```diff\n<unified diff>\n```\n"
    )

    with acquire(handle):
        response = model_client.generate(handle.model_name, prompt).strip()

    file_path, diff, description = _parse_patch_response(response)
    return Patch(
        file_path=file_path,
        diff=diff,
        description=description,
    )


def _parse_patch_response(response: str) -> tuple[str, str, str]:
    file_path = "unknown"
    description = "Auto-generated patch"
    diff = ""

    for line in response.splitlines():
        line_stripped = line.strip()
        lower = line_stripped.lower()
        if lower.startswith("file:") or lower.startswith("filepath:"):
            parsed_path = line_stripped.split(":", 1)[1].strip().strip("`")
            if parsed_path:
                file_path = parsed_path
        elif lower.startswith("description:"):
            parsed_desc = line_stripped.split(":", 1)[1].strip()
            if parsed_desc:
                description = parsed_desc

    if "```diff" in response:
        diff = response.split("```diff", 1)[1].split("```", 1)[0].strip()
    elif "```" in response:
        code_block = response.split("```", 1)[1].split("```", 1)[0].strip()
        if "---" in code_block or "+++" in code_block or "@@" in code_block:
            diff = code_block
    elif "---" in response and "+++" in response:
        diff = response.strip()

    # If no diff extracted, use the entire response as the diff (fallback for malformed inputs)
    if not diff:
        diff = response.strip()
    if file_path == "unknown" and diff:
        import re as _re
        m = (_re.search(r"^\+\+\+ [ab]/(.+)$", diff, _re.MULTILINE)
             or _re.search(r"^diff --git a/(\S+)", diff, _re.MULTILINE)
             or _re.search(r"^--- [ab]/(.+)$", diff, _re.MULTILINE))
        if m:
            file_path = m.group(1).strip()
    return file_path, diff, description
