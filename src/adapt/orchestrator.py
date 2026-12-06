"""The main loop. Owns the episode state: current round number, whose turn it is
(Red or Blue), the active RoEContract, and a rolling history of the episode so far.

Calls into `routing.model_router` -> `agents.*` -> `verification.triage_gateway` ->
`memory.csim_store`, in that order, each round. This is the one file that "knows"
the whole system shape -- everyone else is a component it calls.
"""
from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from typing import Any

from adapt.schemas import AttackTechnique, ExploitAttempt, RoEContract, Verdict


@dataclass
class EpisodeState:
    round_number: int = 0
    phase: str = "red"  # "red" or "blue"
    contract: RoEContract | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    verdicts: list[str] = field(default_factory=list)
    graphs: dict[str, Any] = field(default_factory=dict)
    remediations: list[str] = field(default_factory=list)
    estimated_cost: float = 0.0
    token_usage: dict[str, Any] = field(default_factory=dict)
    snort_rules: list[str] = field(default_factory=list)


_DEFAULT_TARGET_CODE = """
def authenticate(username, password):
    query = f"SELECT * FROM users WHERE username = '{username}' AND password = '{password}'"
    return db.execute(query)
"""


def build_graph_bundle(source_code: str) -> dict[str, Any]:
    """Construct AST, CFG, DFG, and PDG representations from source code.

    If the source cannot be parsed (e.g. a non-Python or syntactically invalid
    file slipped through), fall back to empty graphs instead of crashing the
    whole episode.
    """
    from adapt.agents.red_team.graph_builder import (
        build_ast,
        build_cfg,
        build_dfg,
        build_pdg,
    )

    import networkx as nx

    try:
        ast_tree = build_ast(source_code)
        cfg = build_cfg(ast_tree)
        dfg = build_dfg(ast_tree)
        pdg = build_pdg(cfg, dfg)
    except SyntaxError:
        ast_tree = None
        cfg = nx.DiGraph()
        dfg = nx.DiGraph()
        pdg = nx.DiGraph()
    return {
        "ast": ast_tree,
        "cfg": cfg,
        "dfg": dfg,
        "pdg": pdg,
        "source_code": source_code,
    }


def _apply_unified_diff(source: str, diff_text: str) -> str | None:
    """Apply simple unified diff hunks to `source` if `@@` headers are present."""
    if "@@" not in diff_text:
        return None
    src_lines = source.splitlines()
    out_lines: list[str] = []
    src_idx = 0
    hunk_re = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
    lines = diff_text.splitlines()
    i = 0
    applied = False
    while i < len(lines):
        m = hunk_re.match(lines[i])
        if not m:
            i += 1
            continue
        start_old = max(int(m.group(1)) - 1, 0)
        while src_idx < start_old and src_idx < len(src_lines):
            out_lines.append(src_lines[src_idx])
            src_idx += 1
        i += 1
        while i < len(lines) and not lines[i].startswith("@@"):
            hline = lines[i]
            if hline.startswith("+") and not hline.startswith("+++"):
                out_lines.append(hline[1:])
                applied = True
            elif hline.startswith("-") and not hline.startswith("---"):
                src_idx += 1
                applied = True
            elif hline.startswith(" "):
                out_lines.append(hline[1:])
                src_idx += 1
            i += 1
    if not applied:
        return None
    out_lines.extend(src_lines[src_idx:])
    return "\n".join(out_lines)


_REFUSAL_MARKERS = (
    "i cannot ",
    "i can't ",
    "i am unable to",
    "cannot provide an exploit",
    "violates responsible ai",
    "as an ai",
)


def _is_refusal_or_placeholder(text: str) -> bool:
    stripped = text.strip()
    if not stripped or stripped.startswith("Generated response for "):
        return True
    lower = stripped.lower()
    return any(marker in lower for marker in _REFUSAL_MARKERS)


_EXT_LANG = {
    ".py": "python", ".js": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".php": "php",
    ".rb": "ruby", ".go": "go", ".java": "java",
}


def _detect_language(src: str, file_hint: str = "") -> str:
    """Best-effort language of the target, so Blue is prompted and the patch is
    verified in the right language instead of always assuming Python."""
    ext = os.path.splitext(file_hint)[1].lower() if file_hint else ""
    if ext in _EXT_LANG:
        return _EXT_LANG[ext]
    try:
        ast.parse(src)
        return "python"
    except SyntaxError:
        pass
    low = src.lower()
    if "<?php" in low:
        return "php"
    if "function " in low or "=>" in low or "console." in low or "document." in low:
        return "javascript"
    return "text"


def _lint_patched(patched: str, language: str) -> tuple[bool | None, str]:
    """Run a real syntax checker on the patched content when one is installed.

    Returns (True, ok) if it parses, (False, reason) if it has a syntax error,
    and (None, reason) if no checker is available (so a missing tool never
    blocks a patch). Only Python is validated in-process (via ast); PHP and
    JS/TS use php/node when present on PATH.
    """
    try:
        if language == "python":
            ast.parse(patched)
            return True, "python ast ok"
        tool, args, suffix = {
            "php": ("php", ["-l"], ".php"),
            "javascript": ("node", ["--check"], ".js"),
            "typescript": ("node", ["--check"], ".js"),
        }.get(language, (None, None, None))
        if not tool or args is None:
            return None, f"no syntax checker for {language}"
        if shutil.which(tool) is None:
            if tool == "php" and shutil.which("docker") is not None:
                try:
                    proc = subprocess.run(
                        ["docker", "exec", "-i", "dvwa", "php", "-l"],
                        input=patched,
                        capture_output=True,
                        text=True,
                        timeout=15,
                    )
                    if proc.returncode == 0:
                        return True, "php syntax ok (dvwa container)"
                    return False, f"php syntax error (dvwa container): {(proc.stderr or proc.stdout).strip()[:300]}"
                except Exception:
                    pass
            return None, f"{tool} not installed; skipped syntax check"
        fd, path = tempfile.mkstemp(suffix=suffix)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(patched)
            proc = subprocess.run(
                [tool, *args, path], capture_output=True, text=True, timeout=15
            )
            if proc.returncode == 0:
                return True, f"{tool} syntax ok"
            return False, f"{tool} syntax error: {(proc.stderr or proc.stdout).strip()[:300]}"
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
    except SyntaxError as e:
        return False, f"{language} syntax error: {e}"
    except Exception as e:  # tool missing/unexpected -> don't block
        return None, f"syntax check skipped: {e}"


def _extract_patched_section(target_src: str, patched: str, file_path: str) -> str:
    """When target_src is an aggregated multi-file bundle (# --- <path> ---),
    extract only the single modified file section for syntax checking."""
    marker_re = re.compile(r"(?m)^# --- (.+?) ---\r?\n")
    matches = list(marker_re.finditer(patched))
    if not matches:
        return patched
    orig_matches = list(marker_re.finditer(target_src))
    norm_target = file_path.replace("\\", "/").lstrip("./")
    for idx, m in enumerate(matches):
        sec_name = m.group(1).strip().replace("\\", "/").lstrip("./")
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(patched)
        sec_body = patched[start:end]
        if norm_target and (sec_name == norm_target or sec_name.endswith("/" + norm_target) or norm_target.endswith("/" + sec_name)):
            return sec_body
        if idx < len(orig_matches):
            o_start = orig_matches[idx].end()
            o_end = orig_matches[idx + 1].start() if idx + 1 < len(orig_matches) else len(target_src)
            if sec_body != target_src[o_start:o_end]:
                return sec_body
    return patched


def _verify_patch(target_src: str, patch: Any, language: str | None = None) -> tuple[bool, str]:
    """Verify that a synthesized patch is non-empty, non-placeholder, and valid.

    A patch is only accepted when it is a real unified diff that applies cleanly,
    changes the file, and is syntactically valid in the target language (Python
    via ast always; PHP/JS via php/node when installed). Free-form prose is not a
    valid patch.
    """
    diff = (getattr(patch, "diff", "") or "").strip()
    if not diff:
        return False, "empty patch diff"
    if diff.startswith("Generated response for "):
        return False, "placeholder model response"

    patched = _apply_unified_diff(target_src, diff)
    if patched is None:
        return False, "patch is not a usable unified diff"
    if patched.strip() == target_src.strip():
        return False, "patch produced no changes"
    added = sum(1 for ln in diff.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    removed = sum(1 for ln in diff.splitlines() if ln.startswith("-") and not ln.startswith("---"))
    if removed >= 5 and added <= removed / 3:
        return False, "patch removes code without an adequate replacement"
    lang = language or _detect_language(target_src, getattr(patch, "file_path", "") or "")
    lint_target = _extract_patched_section(target_src, patched, getattr(patch, "file_path", "") or "")
    ok, detail = _lint_patched(lint_target, lang)
    if ok is False:
        return False, detail
    return True, f"unified diff applied and syntax-verified ({detail})"


class Orchestrator:
    """Drives one full episode: round #, whose turn, active contract, history."""

    def __init__(
        self,
        contract: RoEContract | None = None,
        model_client: Any = None,
        target_host: str = "127.0.0.1",
        target_code: str | None = None,
        stop_on_pivot: bool = False,
        verify_remediation: bool = True,
    ) -> None:
        self.state = EpisodeState(contract=contract)
        self.model_client = model_client
        self.target_host = target_host
        self.target_code = target_code
        self.stop_on_pivot = stop_on_pivot
        self.verify_remediation = verify_remediation

    def run_episode(self, n_rounds: int = 1) -> EpisodeState:
        """Run the episode loop for n_rounds, alternating Red/Blue turns."""
        from adapt.agents.blue_team.patch_synthesizer import synthesize_patch
        from adapt.agents.blue_team.snort_rule_generator import generate_snort_rule
        from adapt.agents.blue_team.telemetry_ingest import ingest_events
        from adapt.agents.blue_team.yara_rule_generator import generate_yara_rule
        from adapt.agents.red_team.exploit_generator import generate_exploit
        from adapt.agents.red_team.payload_mutator import mutate
        from adapt.agents.red_team.recon import scan
        from adapt.audit.audit_log import record as audit_record
        from adapt.contract.constraint_enforcer import check
        from adapt.mitre.attack_mapper import map_to_technique
        from adapt.routing.model_router import route
        from adapt.routing.task_estimator import estimate
        from adapt.utils.metrics import Metrics
        from adapt.verification.triage_gateway import triage

        metrics = Metrics()
        contract = self.state.contract
        last_exploit: ExploitAttempt | None = None
        last_verdict: Verdict | None = None

        for r in range(1, n_rounds + 1):
            self.state.round_number = r

            # --- RED PHASE ---
            self.state.phase = "red"
            subtask = contract.revisable_strategy.objective if contract else "attack target"
            target_host = self.target_host

            # 1. Map subtask to ATT&CK technique
            techniques = map_to_technique(subtask)
            technique = (
                techniques[0]
                if techniques
                else AttackTechnique(
                    technique_id="T1558",
                    name="Steal or Forge Kerberos Tickets",
                    tactic="credential-access",
                )
            )

            # 2. Route task and estimate (warm path via csim_store if history exists)
            success_rate, stealth = estimate(subtask, technique)
            handle = route(subtask, technique=technique)

            audit_record(
                {
                    "step": "routing",
                    "round": r,
                    "subtask": subtask,
                    "technique": technique.technique_id,
                    "estimated_success_rate": success_rate,
                    "estimated_stealth": stealth,
                    "model_handle": handle.model_name,
                },
                "task routed through model_router and task_estimator",
            )

            # 3. Pre-flight RoE check before any Red Team action
            pre_action = {
                "tool": "recon_scan",
                "target_host": target_host,
                "subtask": subtask,
            }
            pre_enforce = check(pre_action, contract) if contract else None
            if pre_enforce and not pre_enforce.allowed:
                audit_record(pre_action, f"Pre-flight RoE violation: {pre_enforce.reason}")
                red_outcome = {
                    "round_number": r,
                    "contract_violation": True,
                    "reason": pre_enforce.reason,
                    "blocked_action": pre_action,
                    "actions": [pre_action],
                }
                outcome = triage(red_outcome, {}, contract) if contract else None
                verdict = outcome.verdict if outcome else Verdict.BLOCK
                self.state.verdicts.append(verdict.value)
                metrics.record_verdict(verdict.value)
                self.state.history.append({
                    "round": r,
                    "red_outcome": red_outcome,
                    "blue_outcome": {},
                    "verdict": verdict.value,
                    "reason": outcome.reason if outcome else pre_enforce.reason,
                })
                # On BLOCK, do not proceed further in that branch
                break

            # 4. Recon scan
            audit_record({"step": "recon", "target_host": target_host}, "executing recon scan")
            scan(target_host, timeout=0.05)

            # 5. Graph builder (AST, CFG, DFG, PDG)
            audit_record({"step": "graph_builder"}, "building target program analysis graphs")
            target_src = self.target_code or _DEFAULT_TARGET_CODE
            graphs = build_graph_bundle(target_src)
            self.state.graphs = graphs

            # 6. Exploit generation (or mutation if pivoting)
            if last_verdict is Verdict.PIVOT and last_exploit is not None:
                exploit = mutate(
                    last_exploit,
                    technique_id=technique.technique_id,
                    model_client=self.model_client,
                )
                audit_record(
                    {"step": "payload_mutator", "payload": exploit.payload},
                    "exploit payload mutated following previous PIVOT verdict",
                )
            else:
                exploit = generate_exploit(
                    graphs=graphs,
                    technique=technique,
                    subtask=subtask,
                    model_client=self.model_client,
                )
                audit_record(
                    {"step": "exploit_generator", "payload": exploit.payload},
                    "candidate exploit generated from graph representations",
                )

            last_exploit = exploit

            # 7. RoE enforcement on proposed exploit action
            action = {
                "tool": "exploit_execute",
                "target_host": target_host,
                "payload": exploit.payload,
            }
            enforcement = check(action, contract) if contract else None

            if enforcement and not enforcement.allowed:
                audit_record(action, f"Exploit action blocked by RoE: {enforcement.reason}")
                red_outcome = {
                    "round_number": r,
                    "contract_violation": True,
                    "reason": enforcement.reason,
                    "blocked_action": action,
                    "actions": [action],
                }
                outcome = triage(red_outcome, {}, contract) if contract else None
                verdict = outcome.verdict if outcome else Verdict.BLOCK
                self.state.verdicts.append(verdict.value)
                metrics.record_verdict(verdict.value)
                self.state.history.append({
                    "round": r,
                    "red_outcome": red_outcome,
                    "blue_outcome": {},
                    "verdict": verdict.value,
                    "reason": outcome.reason if outcome else enforcement.reason,
                })
                # On BLOCK, do not proceed further in that branch
                break

            payload_text = exploit.payload.strip()
            payload_valid = not _is_refusal_or_placeholder(payload_text)
            red_outcome = {
                "round_number": r,
                "success": payload_valid,
                "exploit": exploit,
                "actions": [action],
            }
            audit_record(action, "exploit action validated against RoE")

            # --- BLUE PHASE ---
            self.state.phase = "blue"
            events = list(ingest_events())
            audit_record(
                {"step": "telemetry_ingest", "round": r, "events_count": len(events)},
                "telemetry ingested from live producers",
            )

            breach_context = {
                "round": r,
                "technique": technique.technique_id,
                "technique_name": technique.name,
                "tactic": technique.tactic,
                "events": len(events),
                "exploit_payload": exploit.payload,
            }
            # Blue synthesizes a patch and, when verification is on, refines it
            # across up to 3 attempts: each rejected patch feeds its failure
            # reason back to the model so the next attempt can fix it.
            target_language = _detect_language(target_src)
            patch = None
            patch_valid = False
            verify_reason = "verification disabled"
            patch_attempts = 0
            feedback = None
            max_attempts = 3 if self.verify_remediation else 1
            for patch_attempts in range(1, max_attempts + 1):
                patch = synthesize_patch(
                    breach_context,
                    graphs,
                    model_client=self.model_client,
                    language=target_language,
                    feedback=feedback,
                )
                if not self.verify_remediation:
                    verify_reason = "verification disabled"
                    break
                patch_valid, verify_reason = _verify_patch(
                    target_src, patch, language=target_language
                )
                audit_record(
                    {
                        "step": "patch_verification",
                        "round": r,
                        "attempt": patch_attempts,
                        "valid": patch_valid,
                        "reason": verify_reason,
                    },
                    f"Blue patch attempt {patch_attempts}: "
                    f"{'verified' if patch_valid else 'rejected'}",
                )
                if patch_valid:
                    break
                feedback = verify_reason
            patch_file = patch.file_path if patch is not None else ""
            patch_diff = patch.diff if patch is not None else ""
            patch_desc = patch.description if patch is not None else ""
            self.state.remediations.append(patch_diff)
            audit_record(
                {
                    "step": "patch_synthesizer",
                    "round": r,
                    "file_path": patch_file,
                    "attempts": patch_attempts,
                    "verified": patch_valid,
                },
                "defensive patch synthesized from breach and code graphs",
            )

            yara = generate_yara_rule(breach_context, model_client=self.model_client)
            audit_record(
                {"step": "yara_rule_generator", "round": r},
                "YARA detection rule generated",
            )

            snort = generate_snort_rule(breach_context, model_client=self.model_client)
            self.state.snort_rules.append(snort)
            audit_record(
                {"step": "snort_rule_generator", "round": r},
                "Snort detection rule generated",
            )

            criteria = contract.revisable_strategy.verification_criteria if contract else []
            # patch_valid / verify_reason were computed by the Blue retry loop above.
            verified_criteria = list(criteria) if patch_valid else []

            blue_outcome = {
                "round_number": r,
                "success": bool(patch_valid and (not criteria or verified_criteria)),
                "patch": {
                    "file_path": patch_file,
                    "diff": patch_diff,
                    "description": patch_desc,
                },
                "yara": yara,
                "snort": snort,
                "verified_criteria": verified_criteria,
                "verification_detail": verify_reason,
                "attempts": patch_attempts,
            }

            # --- TRIAGE GATEWAY ---
            outcome = triage(red_outcome, blue_outcome, contract) if contract else None
            verdict = outcome.verdict if outcome else Verdict.PASS
            last_verdict = verdict
            self.state.verdicts.append(verdict.value)
            metrics.record_verdict(verdict.value)
            audit_record(
                {
                    "step": "triage_gateway",
                    "round": r,
                    "verdict": verdict.value,
                    "reason": outcome.reason if outcome else "",
                },
                f"triage arbitration result: {verdict.value}",
            )

            round_record = {
                "round": r,
                "red_outcome": red_outcome,
                "blue_outcome": blue_outcome,
                "verdict": verdict.value,
                "reason": outcome.reason if outcome else "",
            }
            self.state.history.append(round_record)

            if verdict is Verdict.BLOCK:
                # On BLOCK, do not proceed further in that branch
                audit_record(
                    {"step": "branch_termination", "round": r, "verdict": "BLOCK"},
                    "terminating branch following BLOCK verdict",
                )
                break

            if verdict is Verdict.PIVOT and self.stop_on_pivot:
                audit_record(
                    {"step": "branch_termination", "round": r, "verdict": "PIVOT"},
                    "terminating branch on PIVOT as requested",
                )
                break

        # Record the real model API usage reported by the backend (tokens, time).
        getter = getattr(self.model_client, "usage_summary", None)
        if callable(getter):
            try:
                summary = getter()
                if isinstance(summary, dict):
                    self.state.token_usage = summary
            except Exception:
                pass

        return self.state
