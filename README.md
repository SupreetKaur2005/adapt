# A.D.A.P.T.

**Live Website:** https://adapt-gray.vercel.app

**A.D.A.P.T.** is a fully local, LLM-routed red-team / blue-team cyber-range simulator.
A White Team agent maintains a Rules-of-Engagement contract (`K_t`); a Red Team agent
attacks seeded, sandboxed targets (including live web targets and a simulated AD/Kerberos domain) while a
Blue Team agent detects and patches; every action is routed across local model tiers
(via Ollama) by a cost/stealth-aware router (TOPAZ) and scored against a MITRE ATT&CK
skill space. Outcomes are triaged as `PASS` / `BLOCK` / `PIVOT`, with every `BLOCK`
written to an audit log and every `PASS` committed to a vector-backed episodic memory
(CSIM) that improves future routing decisions.

No cloud APIs are used anywhere in the pipeline -- models, embeddings, and the vector
store all run locally.

## How to Use on the Website

Open **https://adapt-gray.vercel.app**:

1. **Explore Overview (`OVERVIEW`):**
   - Review the 3-step pipeline, Red / Blue / White agent roles, honest pros & cons, and team ownership.
2. **Watch the Captured Run (`DEMO` or `▶ WATCH THE DEMO`):**
   - Replays a real captured DVWA episode with live SQL-injection before/after HTTP proof, Red payloads, Blue unified-diff patches, YARA signatures, Snort rules, and White Team verdicts.
   - Use the **OUTCOME** chart switcher to inspect **TOPAZ Routing** (tokens & latency per model), **Findings & Verdicts**, and **Live SQLi**.
3. **Run Live on Your Own Code (`USE IT` or `RUN IT ON YOUR CODE`):**
   - Because inference and Docker sandboxing run locally on your machine, start the local backend first (see [Quickstart](#quickstart) below):
     ```bash
     python -m uvicorn ui.app:app --host 127.0.0.1 --port 8000 --reload
     ```
   - On **https://adapt-gray.vercel.app** (or `http://127.0.0.1:8000`), open **USE IT**:
     - **Submit a target:** Paste a **Git Repository URL** or upload a **`.zip` archive**, choose the number of **Passes / Rounds**, and click **`▶ LAUNCH EPISODE`**. A.D.A.P.T. builds program-analysis graphs, runs the Red → Blue → White loop, boots an isolated per-target Docker container (Python, Node, PHP, static web, or custom `Dockerfile`) to probe HTTP endpoints (SQLi, XSS, Command Injection, Path Traversal), applies Blue's patches, and re-tests.
     - **Quick Live SQLi:** With the DVWA container running (`docker compose -f docker/docker-compose.yml up -d`), click **`⚡ QUICK LIVE SQLi (DVWA)`** to fire a live SQL-injection and verify secure-mode defense on `http://localhost:8082`.
   - Click **`EXPORT REPORT (.MD)`** after a run to download the full Markdown audit report.

## Architecture at a glance

- **`src/adapt/orchestrator.py`** -- the episode loop: round number, whose turn, active
  contract, history.
- **`contract/`** -- the RoE contract (`FrozenConstraints` + `RevisableStrategy`) and its
  single enforcement point.
- **`mitre/`** -- maps subtasks onto MITRE ATT&CK techniques (`S_cyber`).
- **`routing/`** -- TOPAZ: computes CUV (cost/success/stealth) and routes each subtask to
  a local model tier.
- **`agents/red_team/`**, **`agents/blue_team/`** -- the two adversarial agents and their
  sandbox tools.
- **`verification/`** -- the `PASS`/`BLOCK`/`PIVOT` triage gateway.
- **`memory/`** -- CSIM, the episodic "vaccine registry" (local Chroma vector store).
- **`sandbox/`** -- Mininet network fabric, AD lab, vulnerable targets, telemetry
  producers (eBPF + Sysmon-Linux).
- **`baseline/`**, **`eval/`** -- monolithic-LLM and traditional-scanner baselines, plus
  the cost-delta analysis they're compared against.

See [`ADAPT_File_Details.md`](ADAPT_File_Details.md) for the complete file-by-file spec,
and [`docs/architecture.md`](docs/architecture.md) / [`docs/roe_contract_spec.md`](docs/roe_contract_spec.md)
for narrative detail.

## Quickstart

### 1. Install dependencies
```bash
pip install -r requirements.txt
# Or editable install with dev/test dependencies:
pip install -e ".[dev]"
```

### 2. Start Ollama & pull local models
Ensure [Ollama](https://ollama.com/) is installed and running (`ollama serve`, listening on `http://localhost:11434`), then pull the models used by `config/model_registry.yaml`:
```bash
ollama pull qwen2.5:0.5b
ollama pull qwen3.5
ollama pull qwen2.5-coder:7b
ollama pull nomic-embed-text
# Or pull the full registry set:
./scripts/pull_local_models.sh
```

### 3. Start Docker Desktop & (optional) DVWA sandbox
Docker is required for per-target live HTTP container verification (`src/adapt/sandbox/target_runner.py`) and the DVWA demo target:
```bash
docker compose -f docker/docker-compose.yml up -d
```
DVWA will be available at `http://localhost:8082`.

### 4. Run the Web UI (local backend for `http://127.0.0.1:8000` & Vercel)
```bash
python -m uvicorn ui.app:app --host 127.0.0.1 --port 8000 --reload
```
Open `http://127.0.0.1:8000` in your browser—or use **USE IT** on **https://adapt-gray.vercel.app**, which connects directly to `http://127.0.0.1:8000` via CORS.

### 5. Run a simulation episode (CLI)
```bash
python scripts/run_simulation.py --rounds 5 --objective "discover kerberos services and patch tickets"
```
This executes the Red/Blue episode loop and writes a summary to `simulation_report.md`.

### 6. Rebuild & deploy the static site (optional)
After capturing a new demo run (`POST /api/save_demo/<sim_id>`):
```bash
python scripts/build_site.py
npx vercel deploy --prod
```

### 7. Run evaluation & cost analysis
```bash
python -c "from eval.run_comparison import run_comparison; print(run_comparison(n_rounds=3))"
```

### 8. Run the test suite
Mocks all local-model calls so no GPU or running Ollama server is required:
```bash
python -m pytest
```

## Performance Optimizations (v2.1+)

This release includes targeted caching optimizations to increase routing speed
without compromising safety or functionality:

- **CUV Score Caching** (`src/adapt/routing/cuv_calculator.py`): Scores for identical
  `(subtask, technique_id, tactic, model)` tuples are cached and automatically invalidated
  when CSIM history changes.

- **Route Decision Caching** (`src/adapt/routing/model_router.py`): `route()` caches
  `ModelHandle` decisions by `(subtask, technique_id, tactic)` and invalidates on CSIM
  updates (`commit()` / `clear()`).

- **Task Estimate Caching** (`src/adapt/routing/task_estimator.py`): `estimate()` caches
  `(subtask, technique_id, tactic)` results and invalidates on CSIM updates, preventing
  repeated CSIM store queries across model tiers.
