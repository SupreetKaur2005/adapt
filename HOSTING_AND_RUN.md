# A.D.A.P.T. — run the real engine, capture a demo, host the site

## 1. Prerequisites (one time)
- **Docker Desktop** installed and **running** (needed for the isolated sandbox target, e.g. DVWA).
- **Ollama** installed and running: `ollama serve`
- Pull the models the router uses:
  ```bash
  bash scripts/pull_local_models.sh        # qwen2.5:0.5b, qwen3.5, gemma2:27b, deepseek-coder:33b, nomic-embed-text
  ```
  (These are several GB. For a faster first run you can pull just `qwen2.5:0.5b` and `qwen3.5`.)
- Python deps:
  ```bash
  pip install -r requirements.txt
  ```

## 2. Run the backend (the real, foolproof engine)
```bash
uvicorn ui.app:app --host 127.0.0.1 --port 8000
```
Open http://127.0.0.1:8000 and submit a Git URL or ZIP. Every run now:
- builds a real Rules-of-Engagement contract (White Team governance ON),
- derives the attack objective from the actual code (not always Kerberos),
- reports **real** Ollama token counts and timings (no fake "$"),
- produces patch diffs, **YARA** and **Snort** rules, and per-round White Team verdicts.

## 3. Test target (famous vulnerable app)
- **DVWA** is already in `docker/docker-compose.yml` (`vulnerables/web-dvwa`, port 8082).
- Other well-known options: OWASP Juice Shop (Node), OWASP WebGoat (Java), a vulnerable Flask app for the Python code-graph path.
- Recommended for the captured demo: DVWA (fast, HTTP-attackable, already wired).

## 4. Capture the demo report (a REAL run, not faked)
1. Run one episode from the UI and let it finish.
2. Click **FREEZE AS DEMO** on the results screen (or `POST /api/save_demo/<sim_id>`).
   This writes `data/demo_report.json` — the real logs, timings and token counts.
3. Build the static site:
   ```bash
   python scripts/build_site.py
   ```
   This creates a `site/` folder with the UI and the captured run embedded.

## 5. Host the demo site (static)
The engine itself needs Docker + GPU, so it stays local. Only the **demo site** is hosted.
Deploy the `site/` folder:
- **Vercel:**  `npx vercel deploy site --prod`
- **Netlify:** `npx netlify deploy --dir site --prod`
- **GitHub Pages:** push `site/` to a `gh-pages` branch.

On the hosted site, **LIVE DEMO** replays your captured real run (with its real elapsed time and token count). The Git/ZIP "run live" buttons only work when the local backend is reachable.
