# A.D.A.P.T.

**A.D.A.P.T.** is a fully local, LLM-routed red-team / blue-team cyber-range simulator.
A White Team agent maintains a Rules-of-Engagement contract (`K_t`); a Red Team agent
attacks seeded, sandboxed targets (including a simulated AD/Kerberos domain) while a
Blue Team agent detects and patches; every action is routed across local model tiers
(via Ollama) by a cost/stealth-aware router (TOPAZ) and scored against a MITRE ATT&CK
skill space. Outcomes are triaged as `PASS` / `BLOCK` / `PIVOT`, with every `BLOCK`
written to an audit log and every `PASS` committed to a vector-backed episodic memory
(CSIM) that improves future routing decisions.

No cloud APIs are used anywhere in the pipeline -- models, embeddings, and the vector
store all run locally.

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
# Editable install with dev/test dependencies
pip install -e ".[dev]"

# If running the Web UI (FastAPI + CFG visualization), also install:
pip install fastapi uvicorn matplotlib python-multipart
```

### 2. Start Ollama & pull local models
Ensure [Ollama](https://ollama.com/) is installed and running (`ollama serve`, listening on `http://localhost:11434`), then pull the models defined in `config/model_registry.yaml`:
```bash
./scripts/pull_local_models.sh
```

### 3. (Optional) Start the Docker sandbox
```bash
docker compose -f docker/docker-compose.yml up -d
```

### 4. Run a simulation episode (CLI)
```bash
python scripts/run_simulation.py --rounds 5 --objective "discover kerberos services and patch tickets"
```
This executes the Red/Blue episode loop and writes a summary to `simulation_report.md`.

### 5. Run the Web UI
```bash
uvicorn ui.app:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` in your browser to submit a Git repo URL or ZIP archive, inspect the generated CFG, and download the Markdown report.

### 6. Run evaluation & cost analysis
```bash
python -c "from eval.run_comparison import run_comparison; print(run_comparison(n_rounds=3))"
```

### 7. Run the test suite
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
