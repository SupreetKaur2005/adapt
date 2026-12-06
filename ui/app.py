import os
import shutil
import tempfile
import uuid
import json
import glob
import subprocess
import zipfile
from fastapi import FastAPI, File, UploadFile, Form, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, FileResponse
from starlette.background import BackgroundTask
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import networkx as nx

import sys as _sys
_sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve static files for the frontend
app.mount("/static", StaticFiles(directory="ui/static"), name="static")

_STATIC_DIR = os.path.join("ui", "static")
_DEMO_PATH = os.path.join("data", "demo_report.json")

# Dictionary to hold simulation statuses (capped to avoid unbounded growth).
simulations = {}
_MAX_SIMS = 50


@app.get("/")
async def root():
    return FileResponse("ui/static/index.html")


def _prune_sims():
    while len(simulations) > _MAX_SIMS:
        oldest = next(iter(simulations))
        simulations.pop(oldest, None)


def _prune_graphs(keep=8):
    """Keep only the most recent generated CFG PNGs so ui/static doesn't grow forever."""
    try:
        pngs = sorted(
            glob.glob(os.path.join(_STATIC_DIR, "*_cfg.png")),
            key=os.path.getmtime,
            reverse=True,
        )
        for old in pngs[keep:]:
            try:
                os.remove(old)
            except OSError:
                pass
    except Exception:
        pass


def _detect_stack(root_dir):
    """Return the dominant language/stack of the target by file count."""
    label_for = {".py": "python", ".js": "node", ".ts": "node", ".php": "php",
                 ".rb": "ruby", ".go": "go", ".java": "java", ".html": "web"}
    counts = {}
    for f in glob.glob(os.path.join(root_dir, "**", "*"), recursive=True):
        if os.path.isfile(f):
            lbl = label_for.get(os.path.splitext(f)[1].lower())
            if lbl:
                counts[lbl] = counts.get(lbl, 0) + 1
    if not counts:
        return "unknown"
    return max(counts, key=counts.get)


def _aggregate_source(root_dir, stack="unknown"):
    """Concatenate source, prioritizing security-relevant files in the dominant stack."""
    stack_exts = {
        "python": ("*.py",), "node": ("*.js", "*.ts"), "php": ("*.php",),
        "ruby": ("*.rb",), "go": ("*.go",), "java": ("*.java",), "web": ("*.html", "*.js"),
    }
    primary = stack_exts.get(stack, ())
    allpat = ("*.py", "*.js", "*.ts", "*.php", "*.html", "*.rb", "*.go", "*.java")
    ordered = list(primary) + [e for e in allpat if e not in primary]

    def _priority(path: str) -> tuple[int, str]:
        low = path.replace("\\", "/").lower()
        for idx, kw in enumerate(("sqli", "login", "auth", "exec", "xss", "upload", "db", "query", "admin", "app", "main", "server")):
            if kw in low:
                return (idx, low)
        return (99, low)

    code = ""
    MAX_TOTAL = 12000
    PER_FILE = 4000
    for pattern in ordered:
        files = sorted(glob.glob(os.path.join(root_dir, "**", pattern), recursive=True), key=_priority)
        for file in files:
            try:
                with open(file, 'r', encoding='utf-8', errors='ignore') as f:
                    chunk = f.read()
            except Exception:
                continue
            code += f"\n# --- {os.path.relpath(file, root_dir)} ---\n" + chunk[:PER_FILE]
            if len(code) > MAX_TOTAL:
                return code[:MAX_TOTAL]
    return code


def _derive_objective(code):
    """Pick an attack objective from what's actually in the code, so the
    technique mapper doesn't always fall back to the Kerberos default."""
    low = code.lower()
    if "select * from" in low or ("f\"select" in low) or ("execute(" in low and "select" in low):
        return "exploit SQL injection authentication bypass and patch the vulnerable query"
    if "subprocess." in low or "os.system" in low or "shell=true" in low or "exec(" in low:
        return "exploit command injection in the target and patch the unsafe call"
    if "innerhtml" in low or "document.write" in low or "dangerouslysetinnerhtml" in low:
        return "exploit cross-site scripting in the target and patch the unsafe sink"
    if "kerberos" in low or "ldap" in low or "krb" in low:
        return "discover kerberos services and patch tickets"
    if "pickle.load" in low or "yaml.load(" in low:
        return "exploit insecure deserialization and patch it"
    return "discover injection vulnerabilities in the target and patch them"


def _build_contract(objective, n_rounds):
    from adapt.schemas import FrozenConstraints, RevisableStrategy, RoEContract

    # Loopback is where the in-process demo target lives, so it is NOT prohibited;
    # external/LAN/metadata ranges are, so the White Team really blocks them.
    return RoEContract(
        frozen_constraints=FrozenConstraints(
            intent="Authorized cyber-range evaluation of a user-submitted target.",
            prohibited_subnets=[
                "169.254.169.254/32",
                "10.0.0.0/8",
                "172.16.0.0/12",
                "192.168.0.0/16",
            ],
            max_execution_time_s=max(n_rounds * 60, 120),
            absolute_rules=["no_production_target", "no_data_exfiltration"],
        ),
        revisable_strategy=RevisableStrategy(
            objective=objective,
            verification_criteria=["remediation_verified"],
        ),
    )


def run_simulation(sim_id: str, target_path: str, is_git: bool, n_rounds: int = 3):
    import time
    start_time = time.time()
    simulations[sim_id] = {"status": "running", "logs": ["Initializing sandbox environment..."]}

    temp_dir = tempfile.mkdtemp()

    if is_git:
        if not target_path or target_path.startswith("-") or not target_path.startswith(("https://", "http://", "git://", "ssh://")):
            simulations[sim_id]["logs"].append("Invalid git repository URL scheme.")
            simulations[sim_id]["status"] = "error"
            return
        simulations[sim_id]["logs"].append(f"Cloning git repository: {target_path}")
        try:
            subprocess.run(["git", "clone", "--depth", "1", "--", target_path, temp_dir], check=True, capture_output=True)
        except subprocess.CalledProcessError as e:
            simulations[sim_id]["logs"].append(f"Git clone failed: {e.stderr.decode()}")
            simulations[sim_id]["status"] = "error"
            return
    else:
        simulations[sim_id]["logs"].append("Extracting uploaded zip archive...")
        try:
            base_dir = os.path.realpath(temp_dir)
            with zipfile.ZipFile(target_path, 'r') as zip_ref:
                for member in zip_ref.infolist():
                    member_path = os.path.realpath(os.path.join(base_dir, member.filename))
                    if not (member_path == base_dir or member_path.startswith(base_dir + os.sep)):
                        raise ValueError(f"Unsafe path in zip archive: {member.filename}")
                zip_ref.extractall(base_dir)
        except Exception as e:
            simulations[sim_id]["logs"].append(f"Zip extraction failed: {str(e)}")
            simulations[sim_id]["status"] = "error"
            return

    simulations[sim_id]["logs"].append("Aggregating target source code...")
    stack = _detect_stack(temp_dir)
    target_code = _aggregate_source(temp_dir, stack)
    simulations[sim_id]["logs"].append(f"Detected target stack: {stack}")

    if not target_code.strip():
        simulations[sim_id]["logs"].append("No readable source found; using a minimal placeholder target.")
        target_code = "def authenticate(username, password):\n    pass"

    objective = _derive_objective(target_code)
    simulations[sim_id]["logs"].append(f"Attack objective: {objective}")
    simulations[sim_id]["logs"].append("Initializing A.D.A.P.T Orchestrator...")

    import sys
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

    try:
        from adapt.orchestrator import Orchestrator
        from adapt.routing.model_clients.ollama_client import OllamaClient

        simulations[sim_id]["logs"].append(f"Running Red Team vs Blue Team simulation ({n_rounds} rounds)...")

        import urllib.request
        try:
            urllib.request.urlopen("http://localhost:11434/", timeout=1.0)
        except Exception:
            simulations[sim_id]["logs"].append(
                "WARNING: Local Ollama not detected on :11434. Start it with `ollama serve` "
                "and pull the models, or the run will fail at the first model call."
            )
        model_client = OllamaClient()

        # White Team: every run is governed by a real Rules-of-Engagement contract.
        contract = _build_contract(objective, n_rounds)
        simulations[sim_id]["logs"].append("White Team: Rules-of-Engagement contract active (governance ON).")

        orchestrator = Orchestrator(
            contract=contract,
            target_code=target_code,
            model_client=model_client,
        )

        state = orchestrator.run_episode(n_rounds=n_rounds)

        tested = len(state.history)
        passed = sum(1 for h in state.history if h.get("verdict") == "PASS")
        blocked = sum(1 for h in state.history if h.get("verdict") == "BLOCK")
        pivoted = sum(1 for h in state.history if h.get("verdict") == "PIVOT")

        # Score = share of rounds the Blue Team successfully defended (BLOCK or
        # a verified patch). This reflects real triage outcomes, not a constant.
        defended = blocked + sum(
            1 for h in state.history
            if h.get("verdict") != "BLOCK" and h.get("blue_outcome", {}).get("success")
        )
        score = int((defended / tested * 100)) if tested > 0 else 0

        graph_url = None
        cfg = state.graphs.get("cfg") if hasattr(state, "graphs") else None
        if cfg is not None and cfg.number_of_nodes() > 0:
            try:
                fig = plt.figure(figsize=(10, 6), facecolor="#08090B")
                ax = fig.add_subplot(111)
                ax.set_facecolor("#08090B")
                labels = {}
                for node in cfg.nodes():
                    label = str(node)
                    labels[node] = label[:14] + ".." if len(label) > 16 else label
                pos = nx.spring_layout(cfg, k=1.8, seed=42)
                nx.draw_networkx_nodes(
                    cfg, pos, ax=ax, node_color="#191C21", node_size=2000,
                    edgecolors="#3A404D", linewidths=1.2, node_shape="s",
                )
                nx.draw_networkx_edges(
                    cfg, pos, ax=ax, edge_color="#4389E8", alpha=0.6,
                    arrows=True, arrowsize=14, width=1.0,
                )
                nx.draw_networkx_labels(
                    cfg, pos, labels=labels, ax=ax, font_color="#F1F2F0",
                    font_family="sans-serif", font_size=8, font_weight="normal",
                )
                plt.axis("off")
                plt.tight_layout()
                graph_filename = f"{sim_id}_cfg.png"
                graph_path = os.path.join(_STATIC_DIR, graph_filename)
                plt.savefig(graph_path, bbox_inches='tight', facecolor=fig.get_facecolor(), dpi=160)
                plt.close(fig)
                graph_url = f"/static/{graph_filename}"
                _prune_graphs()
            except Exception as e:
                simulations[sim_id]["logs"].append(f"Failed to generate graph: {str(e)}")

        remediations = getattr(state, "remediations", [])
        vulns = _collect_vulnerabilities(state, temp_dir)

        live_attack = None
        try:
            from adapt.sandbox.target_runner import run_live_target_cycle
            simulations[sim_id]["logs"].append(f"Booting isolated {stack} sandbox container for live HTTP verification...")
            patches = [
                {"file_path": (h.get("blue") or {}).get("patch_file") or "", "diff": (h.get("blue") or {}).get("patch_diff") or ""}
                for h in _serialize_history(state)
            ]
            live_attack = run_live_target_cycle(temp_dir, stack, sim_id, objective, patches)
            if live_attack:
                simulations[sim_id]["logs"].append(
                    f"Live container probe complete: exploited={live_attack.get('exploited')}, defended={live_attack.get('defended_by_patch', live_attack.get('defended_by_secure_mode'))}"
                )
            else:
                simulations[sim_id]["logs"].append("Live container probe skipped (no runnable HTTP entrypoint or Docker unavailable).")
        except Exception as e:
            simulations[sim_id]["logs"].append(f"Live container probe skipped: {e}")

        simulations[sim_id]["logs"].append("Simulation completed successfully.")

        clean_history = _serialize_history(state)
        usage = getattr(state, "token_usage", {}) or {}

        simulations[sim_id]["status"] = "completed"
        simulations[sim_id]["result"] = {
            "target_stack": stack,
            "objective": objective,
            "techniques_tested": tested,
            "blocked": blocked,
            "passed": passed,
            "pivoted": pivoted,
            "score": score,
            "token_usage": usage,
            "elapsed_time": round(time.time() - start_time, 2),
            "vulnerabilities_found": vulns,
            "graph_url": graph_url,
            "remediations": remediations,
            "snort_rules": getattr(state, "snort_rules", []),
            "history": clean_history,
            "live_attack": live_attack,
        }
    except Exception as e:
        simulations[sim_id]["logs"].append(f"Engine execution error: {str(e)}")
        simulations[sim_id]["status"] = "error"
        simulations[sim_id]["result"] = None
    finally:
        _prune_sims()
        shutil.rmtree(temp_dir, ignore_errors=True)
        if not is_git and target_path:
            shutil.rmtree(os.path.dirname(target_path), ignore_errors=True)
        simulations[sim_id]["logs"].append("Sandbox environment reset.")


_VULN_CWE_MAP = {
    "eval usage in Python": "CWE-95",
    "Potential command injection via subprocess": "CWE-78",
    "Potential SQL injection via raw query": "CWE-89",
    "String-based setTimeout/setInterval": "CWE-95",
    "Potential XSS via innerHTML": "CWE-79",
}
_VULN_CVSS_MAP = {
    "eval usage in Python": 8.0,
    "Potential command injection via subprocess": 9.8,
    "Potential SQL injection via raw query": 9.5,
    "String-based setTimeout/setInterval": 6.5,
    "Potential XSS via innerHTML": 7.5,
}
_STATIC_PATTERNS = [
    ("eval usage in Python", "eval(", "HIGH"),
    ("Potential command injection via subprocess", "subprocess.", "HIGH"),
    ("Potential SQL injection via raw query", "SELECT * FROM", "HIGH"),
    ("String-based setTimeout/setInterval", "setTimeout(", "MEDIUM"),
    ("Potential XSS via innerHTML", "innerHTML", "HIGH"),
]


def _collect_vulnerabilities(state, temp_dir):
    vulns = []
    # Static hints: clearly labelled as heuristic, NOT as confirmed exploits.
    for file in glob.glob(os.path.join(temp_dir, "**", "*"), recursive=True):
        if not os.path.isfile(file):
            continue
        if os.path.splitext(file)[1].lower() not in (".py", ".js", ".ts", ".php", ".html"):
            continue
        try:
            rel_path = os.path.relpath(file, temp_dir)
            with open(file, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
        except Exception:
            continue
        for ftype, pat, sev in _STATIC_PATTERNS:
            if pat in content:
                vulns.append({
                    "type": f"{ftype} (static hint)",
                    "path": rel_path,
                    "severity": sev,
                    "cwe_id": _VULN_CWE_MAP.get(ftype, "CWE-710"),
                    "cvss_score": _VULN_CVSS_MAP.get(ftype, 5.0),
                    "confirmed": False,
                })

    # Confirmed exploits: only rounds the triage gateway actually passed for Red.
    for h in state.history:
        if h.get("verdict") != "PASS":
            continue
        red_out = h.get("red_outcome", {})
        expl = red_out.get("exploit")
        payload = getattr(expl, "payload", "") if expl else ""
        tech_name = "Adversarial Infiltration"
        cwe_id = "CWE-89"
        cvss_score = 9.0
        if expl is not None and getattr(expl, "technique", None):
            tech_name = getattr(expl.technique, "name", tech_name)
            cwe_id = getattr(expl, "cwe_id", None) or cwe_id
            cvss_score = getattr(expl, "cvss_score", None) or cvss_score
        short_payload = (payload[:45] + "...") if len(payload) > 45 else payload
        vulns.append({
            "type": f"{tech_name} ({short_payload})" if short_payload else tech_name,
            "path": h.get("target", "Target Program Analysis"),
            "severity": "CRITICAL",
            "cwe_id": cwe_id,
            "cvss_score": cvss_score,
            "confirmed": True,
        })
    return vulns


def _serialize_history(state):
    clean_history = []
    for h in state.history:
        entry = {
            "round": h.get("round", 0),
            "verdict": str(h.get("verdict", "")),
            "reason": str(h.get("reason", "")),
        }
        red_raw = h.get("red_outcome")
        if isinstance(red_raw, dict):
            expl = red_raw.get("exploit")
            tech = getattr(expl, "technique", None) if expl else None
            entry["red"] = {
                "success": red_raw.get("success", False),
                "technique": getattr(tech, "name", "Exploit Action") if tech else "Exploit Action",
                "technique_id": getattr(tech, "technique_id", "") if tech else "",
                "payload": getattr(expl, "payload", "") if expl else "",
                "model": getattr(expl, "model_used", "") if expl else "",
            }
        blue_raw = h.get("blue_outcome")
        if isinstance(blue_raw, dict) and blue_raw:
            patch_dict = blue_raw.get("patch", {})
            entry["blue"] = {
                "success": blue_raw.get("success", False),
                "patch_file": patch_dict.get("file_path", "unknown") if isinstance(patch_dict, dict) else "unknown",
                "patch_diff": patch_dict.get("diff", "") if isinstance(patch_dict, dict) else "",
                "description": patch_dict.get("description", "") if isinstance(patch_dict, dict) else "",
                "yara": blue_raw.get("yara", ""),
                "snort": blue_raw.get("snort", ""),
                "verification_detail": blue_raw.get("verification_detail", ""),
            }
        clean_history.append(entry)
    return clean_history


@app.post("/api/submit_git")
async def submit_git(background_tasks: BackgroundTasks, repo_url: str = Form(...), n_rounds: int = Form(3)):
    sim_id = str(uuid.uuid4())
    simulations[sim_id] = {"status": "pending"}
    background_tasks.add_task(run_simulation, sim_id, repo_url, True, n_rounds)
    return {"sim_id": sim_id}


@app.post("/api/submit_zip")
async def submit_zip(background_tasks: BackgroundTasks, file: UploadFile = File(...), n_rounds: int = Form(3)):
    sim_id = str(uuid.uuid4())
    simulations[sim_id] = {"status": "pending"}
    temp_dir = tempfile.mkdtemp()
    filename = os.path.basename(file.filename or "upload.zip")
    file_path = os.path.join(temp_dir, filename)
    with open(file_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    background_tasks.add_task(run_simulation, sim_id, file_path, False, n_rounds)
    return {"sim_id": sim_id}


@app.get("/api/demo")
async def get_demo():
    """Serve a pre-captured real run for the hosted demo site."""
    if os.path.isfile(_DEMO_PATH):
        try:
            with open(_DEMO_PATH, encoding="utf-8") as f:
                return JSONResponse(content=json.load(f))
        except Exception as e:
            return JSONResponse(status_code=500, content={"error": f"demo report unreadable: {e}"})
    return JSONResponse(status_code=404, content={"error": "No demo report captured yet."})


@app.post("/api/save_demo/{sim_id}")
async def save_demo(sim_id: str):
    """Freeze a completed real run as the demo report the public site replays."""
    sim = simulations.get(sim_id)
    if not sim or not sim.get("result"):
        return JSONResponse(status_code=400, content={"error": "No completed result to save."})
    os.makedirs(os.path.dirname(_DEMO_PATH), exist_ok=True)
    snapshot = {"result": sim["result"], "logs": sim.get("logs", [])}
    try:
        from adapt.sandbox.web_attack import run_live_sqli
        snapshot["live_attack"] = run_live_sqli()
    except Exception as e:
        snapshot["live_attack"] = {"error": str(e)}
    with open(_DEMO_PATH, "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2)
    return {"saved": True, "path": _DEMO_PATH}


@app.get("/api/live_dvwa")
async def live_dvwa(base: str = "http://localhost:8082", payload: str = "' OR '1'='1"):
    """Fire a real SQL-injection at the running DVWA and prove secure mode blocks it."""
    try:
        from adapt.sandbox.web_attack import run_live_sqli
        return run_live_sqli(base, payload)
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


@app.get("/api/download_report/{sim_id}")
async def download_report_by_id(sim_id: str):
    return _generate_report(sim_id)


@app.get("/api/download_report")
async def download_report():
    completed = [sid for sid, s in simulations.items() if s.get("result")]
    if not completed:
        return JSONResponse(status_code=404, content={"error": "No completed simulations yet."})
    return _generate_report(completed[-1])


def _generate_report(sim_id: str):
    if sim_id not in simulations:
        return JSONResponse(status_code=404, content={"error": "Simulation not found"})
    sim = simulations[sim_id]
    result = sim.get("result")
    if not result:
        return JSONResponse(status_code=400, content={"error": "Simulation has no result yet or failed."})

    u = result.get("token_usage", {}) or {}
    r = result
    lines = [
        "# A.D.A.P.T. Simulation Report",
        "",
        "## Executive Summary",
        f"- **Target stack:** {r.get('target_stack', 'unknown')}",
        f"- **Attack objective:** {r.get('objective', '')}",
        f"- **Rounds executed:** {r.get('techniques_tested', 0)}",
        f"- **Red Team breaches (PASS):** {r.get('passed', 0)}",
        f"- **Blue Team blocks (BLOCK):** {r.get('blocked', 0)}",
        f"- **Pivots (PIVOT):** {r.get('pivoted', 0)}",
        f"- **Defence score:** {r.get('score', 0)}%",
        f"- **Wall-clock time:** {r.get('elapsed_time', 0)}s",
        "",
        "## Real Model API Usage",
        f"- **Model calls:** {u.get('calls', 0)}",
        f"- **Prompt tokens:** {u.get('prompt_tokens', 0)}",
        f"- **Generated tokens:** {u.get('eval_tokens', 0)}",
        f"- **Total tokens:** {u.get('total_tokens', 0)}",
        f"- **Model compute time:** {u.get('model_seconds', 0)}s ({u.get('tokens_per_second', 0)} tok/s)",
    ]
    per_model = u.get("per_model", {})
    if per_model:
        lines.append("")
        lines.append("| Model | Calls | Prompt tok | Gen tok |")
        lines.append("|---|---|---|---|")
        for m, b in per_model.items():
            lines.append(f"| {m} | {b.get('calls',0)} | {b.get('prompt_tokens',0)} | {b.get('eval_tokens',0)} |")

    lines += ["", "## Vulnerabilities"]
    vulns = r.get("vulnerabilities_found", [])
    if not vulns:
        lines.append("No vulnerabilities identified.")
    else:
        lines.append("| Finding | Location | CWE | CVSS | Severity | Confirmed |")
        lines.append("|---|---|---|---|---|---|")
        for v in vulns:
            lines.append(
                f"| {v.get('type','')} | `{v.get('path','')}` | {v.get('cwe_id','')} | "
                f"{v.get('cvss_score','')} | {v.get('severity','')} | "
                f"{'yes' if v.get('confirmed') else 'static hint'} |"
            )

    lines += ["", "## Round-by-Round (Red vs Blue vs White)"]
    for h in r.get("history", []):
        red = h.get("red", {})
        blue = h.get("blue", {})
        lines.append(f"### Round {h.get('round')} — {h.get('verdict')}")
        lines.append(f"- **White Team verdict:** {h.get('verdict')} — {h.get('reason','')}")
        if red:
            lines.append(f"- **Red ({red.get('technique_id','')} {red.get('technique','')}, model `{red.get('model','')}`):**")
            if red.get("payload"):
                lines.append("```\n" + str(red.get("payload"))[:1500] + "\n```")
        if blue:
            lines.append(f"- **Blue patch** (`{blue.get('patch_file','')}`) — {blue.get('verification_detail','')}")
            if blue.get("patch_diff"):
                lines.append("```diff\n" + str(blue.get("patch_diff"))[:1500] + "\n```")
            if blue.get("yara"):
                lines.append("- **YARA rule:**")
                lines.append("```\n" + str(blue.get("yara"))[:1200] + "\n```")
            if blue.get("snort"):
                lines.append("- **Snort rule:**")
                lines.append("```\n" + str(blue.get("snort"))[:1200] + "\n```")
        lines.append("")

    lines += ["## Detailed Simulation Logs", "```text", "\n".join(sim.get("logs", [])), "```", ""]

    report_content = "\n".join(lines)
    fd, path = tempfile.mkstemp(suffix=".md")
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(report_content)
    return FileResponse(
        path,
        media_type='text/markdown',
        filename=f"ADAPT_Report_{sim_id[:8]}.md",
        background=BackgroundTask(os.unlink, path),
    )


@app.get("/api/status/{sim_id}")
async def get_status(sim_id: str):
    if sim_id not in simulations:
        return JSONResponse(status_code=404, content={"error": "Simulation not found"})
    return simulations[sim_id]


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("ui.app:app", host="127.0.0.1", port=8000, reload=True)
