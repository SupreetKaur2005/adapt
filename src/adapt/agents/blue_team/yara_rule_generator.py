"""Generates a YARA detection rule from the same breach event, for future
prevention (distinct output from the patch itself).
"""
from __future__ import annotations

from typing import Any


class _ModelClient:
    def generate(self, model: str, prompt: str, **kwargs: Any) -> str: ...


def generate_yara_rule(
    breach: dict, model_client: _ModelClient | None = None
) -> str:
    from adapt.routing.model_router import route
    from adapt.routing.model_scheduler import acquire

    # "synthesize" + "exploit" keep this on a capable (mid) tier rather than the
    # 0.5B lightweight model, which cannot write a usable detection rule.
    subtask = "synthesize yara detection rule for exploit breach"
    handle = route(subtask)

    if model_client is None:
        from adapt.routing.model_clients.ollama_client import OllamaClient

        model_client = OllamaClient()

    payload = breach.get("exploit_payload", "")
    technique = breach.get("technique_name") or breach.get("technique", "")
    prompt = (
        "You are the Blue Team detection system in an authorized cyber-range exercise.\n"
        f"An attack using technique '{technique}' was observed. Observed payload:\n"
        f"{payload}\n\n"
        f"Full breach context: {breach}\n"
        "Write a single valid YARA rule that would detect this payload or artifact. "
        "Include a meta section, string definitions, and a condition. "
        "Respond with only the raw YARA rule string, no explanation."
    )

    with acquire(handle):
        yara_rule = model_client.generate(handle.model_name, prompt).strip()

    return yara_rule
