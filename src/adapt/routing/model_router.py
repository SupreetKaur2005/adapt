"""Given a CUV score, picks a tier from config/model_registry.yaml and returns
the actual model handle.
"""
from __future__ import annotations

import functools
from dataclasses import dataclass
from pathlib import Path

import yaml

from adapt.schemas import AttackTechnique

_REGISTRY_PATH = Path(__file__).resolve().parents[3] / "config" / "model_registry.yaml"


@dataclass
class ModelHandle:
    tier: str
    model_name: str


@functools.lru_cache(maxsize=1)
def load_registry() -> dict:
    """Read config/model_registry.yaml. Cached -- call `load_registry.cache_clear()`
    in tests that need to reload it.
    """
    with _REGISTRY_PATH.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def tier_for_model(model_name: str) -> str:
    registry = load_registry()
    for tier_name, tier_cfg in registry["tiers"].items():
        if model_name in tier_cfg["models"]:
            return tier_name
    raise ValueError(f"model {model_name!r} not found in any tier")


# Cache for routing decisions: (subtask, technique_id, tactic, prefer_tier) -> ModelHandle
_route_cache: dict[tuple[str, str, str, str], ModelHandle] = {}

# Tiers kept out of the default routing pool; selected only via prefer_tier.
_SPECIAL_TIERS = {"code"}

# Cached set of locally-installed model tags (or None if Ollama is unreachable).
_installed_cache: set[str] | None = None
_installed_checked = False


def clear_route_cache() -> None:
    """Invalidate cached routing decisions (e.g. when CSIM or registry changes)."""
    _route_cache.clear()
    global _installed_cache, _installed_checked
    _installed_cache = None
    _installed_checked = False


def installed_models() -> set[str] | None:
    """Return the set of model tags Ollama reports as installed, or None if the
    local Ollama can't be reached (so callers treat "unknown" as "don't filter").
    Cached for the process; cleared by ``clear_route_cache()``.
    """
    global _installed_cache, _installed_checked
    if _installed_checked:
        return _installed_cache
    _installed_checked = True
    try:
        import json
        import urllib.request

        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        _installed_cache = {m.get("name", "") for m in data.get("models", []) if m.get("name")}
    except Exception:
        _installed_cache = None
    return _installed_cache


def _model_installed(model_name: str, installed: set[str]) -> bool:
    """A registry model counts as installed if its tag matches, allowing the
    implicit ':latest' tag (registry 'qwen3.5' <-> installed 'qwen3.5:latest')."""
    if model_name in installed:
        return True
    if f"{model_name}:latest" in installed:
        return True
    if ":" not in model_name and any(t.split(":", 1)[0] == model_name for t in installed):
        return True
    return False


def _candidate_pairs(registry: dict, tiers: list[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for tier_name in tiers:
        cfg = registry["tiers"].get(tier_name)
        if not cfg:
            continue
        for model_name in cfg["models"]:
            pairs.append((tier_name, model_name))
    return pairs


def route(
    subtask: str,
    technique: AttackTechnique | None = None,
    prefer_tier: str | None = None,
) -> ModelHandle:
    """Score candidate models via CUV and return the best installed handle.

    The default pool is the general tiers (special tiers like ``code`` are only
    considered when requested via ``prefer_tier``). Models that Ollama does not
    report as installed are filtered out so the router never selects a model the
    machine can't run; if the requested tier has nothing installed it falls back
    to an installed general model rather than crashing the run.

    If `technique` isn't supplied, attempt to map the subtask onto an ATT&CK
    technique; falls back to a placeholder technique if the mapper isn't built
    yet.
    """
    from adapt.routing.cuv_calculator import compute_cuv

    if technique is None:
        try:
            from adapt.mitre.attack_mapper import map_to_technique

            techniques = map_to_technique(subtask)
            technique = techniques[0] if techniques else None
        except NotImplementedError:
            technique = None
        if technique is None:
            technique = AttackTechnique(
                technique_id="UNKNOWN", name="unknown", tactic="discovery"
            )

    cache_key = (subtask, technique.technique_id, technique.tactic, prefer_tier or "")
    if cache_key in _route_cache:
        return _route_cache[cache_key]

    registry = load_registry()
    all_tiers = list(registry["tiers"].keys())
    default_tiers = [t for t in all_tiers if t not in _SPECIAL_TIERS]

    if prefer_tier and prefer_tier in registry["tiers"]:
        requested = _candidate_pairs(registry, [prefer_tier])
    else:
        requested = _candidate_pairs(registry, default_tiers)

    installed = installed_models()

    def _filter(pairs: list[tuple[str, str]]) -> list[tuple[str, str]]:
        if installed is None:
            return pairs
        return [(t, m) for (t, m) in pairs if _model_installed(m, installed)]

    candidates = _filter(requested)
    if not candidates:
        # Requested tier has nothing installed -> fall back to installed general
        # models, then (last resort) the unfiltered general pool.
        candidates = _filter(_candidate_pairs(registry, default_tiers)) or _candidate_pairs(
            registry, default_tiers
        )

    best_tier: str | None = None
    best_model: str | None = None
    best_score = float("-inf")
    for tier_name, model_name in candidates:
        score = compute_cuv(subtask, technique, model_name)
        if score > best_score:
            best_score = score
            best_tier = tier_name
            best_model = model_name

    if best_tier is None or best_model is None:
        raise ValueError("no models found in model_registry.yaml")

    handle = ModelHandle(tier=best_tier, model_name=best_model)
    _route_cache[cache_key] = handle
    return handle
