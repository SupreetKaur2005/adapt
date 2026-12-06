"""Generates a Snort/Suricata IDS rule from a breach event, so the defence can
be deployed at the network boundary (distinct from the YARA file-signature and
from the code patch itself).
"""
from __future__ import annotations

from typing import Any


class _ModelClient:
    def generate(self, model: str, prompt: str, **kwargs: Any) -> str: ...


def generate_snort_rule(breach: dict, model_client: _ModelClient | None = None) -> str:
    from adapt.routing.model_router import route
    from adapt.routing.model_scheduler import acquire

    # "synthesize" + "exploit" keep this on a capable (mid) tier rather than the
    # 0.5B lightweight model, which cannot write a usable detection rule.
    subtask = "synthesize snort detection rule for exploit breach"
    handle = route(subtask)

    if model_client is None:
        from adapt.routing.model_clients.ollama_client import OllamaClient

        model_client = OllamaClient()

    payload = breach.get("exploit_payload", "")
    technique = breach.get("technique_name") or breach.get("technique", "")
    prompt = (
        "You are the Blue Team network-defence system in an authorized cyber-range exercise.\n"
        f"An attack using technique '{technique}' was observed. Observed payload:\n"
        f"{payload}\n\n"
        "Write a single valid Snort 3 / Suricata IDS rule that would detect this "
        "traffic at the network boundary. Use a realistic signature (content match, "
        "pcre, http_uri, etc.), a clear msg, and a sid above 1000000. "
        "Respond with only the rule, no explanation."
    )

    with acquire(handle):
        rule = model_client.generate(handle.model_name, prompt).strip()

    return rule
