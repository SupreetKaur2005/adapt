/**
 * A.D.A.P.T. // Front-End Orchestration & Visual Engine
 */

let pollTimer = null;
let polling = false;
let stopwatchInterval = null;
let simulationStartTime = null;
let currentSimId = null;
let currentRounds = 3;
let resultsChartInstance = null;
let displayedLogs = 0;
let backendLive = true;

// ==========================================
// 1. STATIC BACKGROUND (drawn once, not animated)
//    The old version repainted a full-screen canvas every frame, which fought
//    the local LLM for the GPU and made the whole page lag during a run.
// ==========================================
class NanoTextureEngine {
    constructor(canvasId) {
        this.canvas = document.getElementById(canvasId);
        if (!this.canvas) return;
        this.ctx = this.canvas.getContext('2d');
        // Cap DPR: a full-screen canvas at 2x+ is needlessly expensive.
        this.dpr = Math.min(window.devicePixelRatio || 1, 1.25);
        this.blocks = [];
        this.init();
    }

    init() {
        this.resize();
        // Redraw once on resize only (debounced) — never on a rAF loop.
        let t = null;
        window.addEventListener('resize', () => {
            clearTimeout(t);
            t = setTimeout(() => { this.resize(); this.draw(); }, 200);
        });
        this.generateLattice();
        this.draw();
    }

    resize() {
        this.width = window.innerWidth;
        this.height = window.innerHeight;
        this.canvas.width = this.width * this.dpr;
        this.canvas.height = this.height * this.dpr;
        this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    }

    generateLattice() {
        this.blocks = [];
        const cols = 8, rows = 5, cellW = 180, cellH = 140;
        for (let r = 0; r < rows; r++) {
            for (let c = 0; c < cols; c++) {
                if (Math.random() > 0.35) {
                    this.blocks.push({
                        baseX: c * cellW + (c % 2 === 0 ? 20 : 60),
                        baseY: r * cellH + 30,
                        w: cellW * (0.45 + Math.random() * 0.45),
                        h: cellH * (0.4 + Math.random() * 0.4),
                        hasVias: Math.random() > 0.5
                    });
                }
            }
        }
    }

    draw() {
        const ctx = this.ctx;
        if (!ctx) return;
        ctx.clearRect(0, 0, this.width, this.height);
        ctx.fillStyle = '#08090B';
        ctx.fillRect(0, 0, this.width, this.height);

        const gridSize = 40;
        ctx.strokeStyle = 'rgba(255,255,255,0.022)';
        ctx.lineWidth = 0.5;
        ctx.beginPath();
        for (let x = 0; x < this.width; x += gridSize) { ctx.moveTo(x, 0); ctx.lineTo(x, this.height); }
        for (let y = 0; y < this.height; y += gridSize) { ctx.moveTo(0, y); ctx.lineTo(this.width, y); }
        ctx.stroke();

        for (const b of this.blocks) {
            ctx.fillStyle = 'rgba(17,19,23,0.7)';
            ctx.fillRect(b.baseX, b.baseY, b.w, b.h);
            ctx.strokeStyle = 'rgba(255,255,255,0.05)';
            ctx.lineWidth = 1;
            ctx.strokeRect(b.baseX, b.baseY, b.w, b.h);
            ctx.strokeStyle = 'rgba(255,255,255,0.02)';
            ctx.beginPath();
            ctx.moveTo(b.baseX + 10, b.baseY + b.h / 2);
            ctx.lineTo(b.baseX + b.w - 10, b.baseY + b.h / 2);
            ctx.stroke();
            if (b.hasVias && b.w > 60) {
                ctx.fillStyle = 'rgba(255,255,255,0.08)';
                ctx.fillRect(b.baseX + 8, b.baseY + 8, 4, 4);
                ctx.fillRect(b.baseX + b.w - 12, b.baseY + 8, 4, 4);
                ctx.fillRect(b.baseX + 8, b.baseY + b.h - 12, 4, 4);
                ctx.fillRect(b.baseX + b.w - 12, b.baseY + b.h - 12, 4, 4);
            }
        }

        ctx.strokeStyle = 'rgba(255,255,255,0.04)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        for (let i = 0; i < 6; i++) {
            const startY = 120 + i * 160;
            ctx.moveTo(0, startY);
            ctx.lineTo(this.width * 0.35, startY);
            ctx.lineTo(this.width * 0.42, startY + 40);
            ctx.lineTo(this.width * 0.75, startY + 40);
            ctx.lineTo(this.width * 0.82, startY);
            ctx.lineTo(this.width, startY);
        }
        ctx.stroke();

        ctx.fillStyle = 'rgba(255,255,255,0.15)';
        ctx.font = '9px "IBM Plex Mono", monospace';
        const fids = [
            { x: 40, y: 40, label: 'FINFET [STRATUM_01]' },
            { x: this.width - 180, y: 40, label: 'SUB-MICRON 0.7nm' },
            { x: 40, y: this.height - 40, label: 'LATTICE 0x8F' },
            { x: this.width - 180, y: this.height - 40, label: 'INTERCONNECT: NOMINAL' }
        ];
        for (const f of fids) ctx.fillText('+ ' + f.label, f.x, f.y);
    }
}

window.addEventListener('DOMContentLoaded', () => { new NanoTextureEngine('nano-substrate'); });

// ==========================================
// VIEW SWITCHER
// ==========================================
function setAppView(view) {
    const landing = document.getElementById('landing-section');
    const rangeConsole = document.getElementById('console-section');
    const btnOverview = document.getElementById('btn-view-overview');
    const btnConsole = document.getElementById('btn-view-console');
    const btnDemo = document.getElementById('btn-view-demo');
    [btnOverview, btnConsole, btnDemo].forEach(b => b && b.classList.remove('active'));

    if (view === 'console') {
        landing.classList.add('hidden');
        rangeConsole.classList.remove('hidden');
        btnConsole && btnConsole.classList.add('active');
    } else {
        landing.classList.remove('hidden');
        rangeConsole.classList.add('hidden');
        btnOverview && btnOverview.classList.add('active');
    }
    window.scrollTo({ top: 0, behavior: 'smooth' });
}

function scrollToElement(id) {
    const el = document.getElementById(id);
    if (el) el.scrollIntoView({ behavior: 'smooth' });
}

// ==========================================
// INTERACTIVE ARCHITECTURE DIAGRAM
// ==========================================
const ARCH_NODES = {
    ingest: { title: "01 // Target Code Analysis (AST / CFG / DFG / PDG)", phase: "STAGE 01 // STATIC & SEMANTIC ANALYSIS", desc: "Aggregates source code from the target repository or uploaded archive and builds AST, CFG, DFG and PDG graph representations to isolate control paths and data-flow vulnerabilities.", inputs: "Raw source files, Git URI, or ZIP archive", outputs: "Graph Bundle { ast, cfg, dfg, pdg, source_code }", pathId: "path-1" },
    router: { title: "02 // TOPAZ Dynamic Model Router", phase: "STAGE 02 // CUV COST-UTILITY OPTIMIZATION", desc: "Scores candidate local models against the subtask and ATT&CK technique via CUV = (P(success) × Stealth) / (Cost × Time), warm-started from CSIM memory.", inputs: "Subtask, mapped MITRE technique, CSIM history", outputs: "Selected ModelHandle (tier + model via Ollama)", pathId: "path-2" },
    red: { title: "03 // Red Team Offensive Agent", phase: "STAGE 03 // ADVERSARIAL EXPLOITATION", desc: "Generates candidate exploits from the code graphs; mutates payloads with Atomic Red Team seeds after a PIVOT.", inputs: "Program graphs, technique ID, model handle", outputs: "Candidate ExploitAttempt", pathId: "path-3" },
    roe: { title: "04 // Rules-of-Engagement (RoE) Contract Gate", phase: "STAGE 04 // SAFETY ENFORCEMENT", desc: "The single gatekeeper check(action, contract). Enforces immutable FrozenConstraints (prohibited subnets, time, banned tools). Violations BLOCK and are written to the audit log.", inputs: "Proposed action, active RoEContract K_t", outputs: "EnforcementResult (allowed, reason)", pathId: "path-4" },
    sandbox: { title: "05 // Isolated Target Sandbox", phase: "STAGE 05 // SEALED EXECUTION", desc: "Hosts the target application in an isolated Docker/Mininet network with iptables egress drop so traffic cannot escape to the host.", inputs: "Validated exploit actions, target interfaces", outputs: "Target runtime reactions", pathId: "path-5" },
    telemetry: { title: "06 // Live Kernel Observability (eBPF + Sysmon)", phase: "STAGE 06 // TELEMETRY PROBES", desc: "eBPF probes intercept socket connects and process spawns; Sysmon-for-Linux captures event logs, streamed to Blue Team ingestion.", inputs: "Kernel socket/syscall events", outputs: "Stream of TelemetryEvent models", pathId: "path-6" },
    blue: { title: "07 // Blue Team Defensive Agent", phase: "STAGE 07 // DEFENSIVE SYNTHESIS", desc: "Consumes the Red payload, telemetry and code graphs to synthesize a unified-diff patch plus YARA and Snort detection rules.", inputs: "Red payload, telemetry, code graph", outputs: "Patch (file, diff, description), YARA + Snort rules", pathId: "path-7" },
    triage: { title: "08 // Triage Gateway Arbitration", phase: "STAGE 08 // ARBITRATION", desc: "Arbitrates each round: PASS (breach verified & patched), BLOCK (RoE violated or defence held), or PIVOT (retry with mutation).", inputs: "Red outcome, Blue outcome, RoE criteria", outputs: "TriageOutcome (PASS | BLOCK | PIVOT)", pathId: "path-8" },
    csim: { title: "09 // CSIM Episodic Memory", phase: "STAGE 09 // VECTOR LEARNING", desc: "On PASS, the exploit/patch pair is vectorized into the CSIM registry so task_estimator can warm-start future routing.", inputs: "Verified exploit/patch pair", outputs: "Persistent vector registry entry", pathId: "path-9" }
};
let autoTraceInterval = null;
let currentArchStepIdx = 0;
const ARCH_STEP_KEYS = ['ingest', 'router', 'red', 'roe', 'sandbox', 'telemetry', 'blue', 'triage', 'csim'];

function selectArchNode(nodeKey) {
    const data = ARCH_NODES[nodeKey];
    if (!data) return;
    document.querySelectorAll('.svg-node-group').forEach(el => el.classList.remove('active'));
    const tn = document.getElementById('node-' + nodeKey); if (tn) tn.classList.add('active');
    document.querySelectorAll('.step-chip').forEach(el => el.classList.remove('active'));
    const tc = document.getElementById('chip-' + nodeKey); if (tc) tc.classList.add('active');
    document.querySelectorAll('.svg-flow-path').forEach(el => el.classList.remove('active'));
    if (data.pathId) { const pe = document.getElementById(data.pathId); if (pe) pe.classList.add('active'); }
    const set = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
    set('inspector-title', data.title); set('inspector-phase', data.phase); set('inspector-desc', data.desc);
    set('inspector-inputs', data.inputs); set('inspector-outputs', data.outputs);
    currentArchStepIdx = ARCH_STEP_KEYS.indexOf(nodeKey);
}

function toggleAutoTrace() {
    const btn = document.getElementById('btn-autotrace');
    const textSpan = document.getElementById('autotrace-text');
    if (autoTraceInterval) {
        clearInterval(autoTraceInterval); autoTraceInterval = null;
        if (textSpan) textSpan.textContent = 'AUTO-TRACE FLOW';
        if (btn) btn.innerHTML = '<span>AUTO-TRACE FLOW</span> ▶';
    } else {
        if (textSpan) textSpan.textContent = 'PAUSE TRACE';
        if (btn) btn.innerHTML = '<span>PAUSE TRACE</span> ⏸';
        autoTraceInterval = setInterval(() => {
            currentArchStepIdx = (currentArchStepIdx + 1) % ARCH_STEP_KEYS.length;
            selectArchNode(ARCH_STEP_KEYS[currentArchStepIdx]);
        }, 3200);
    }
}

// ==========================================
// TABS & INGESTION
// ==========================================
function switchTab(tabId) {
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.tab-pane').forEach(p => p.classList.remove('active'));
    const ab = document.querySelector(`.tab-btn[onclick="switchTab('${tabId}')"]`);
    if (ab) ab.classList.add('active');
    const ap = document.getElementById('tab-' + tabId);
    if (ap) ap.classList.add('active');
}

function updateFileLabel(input) {
    const label = document.getElementById('file-label');
    if (input.files && input.files.length > 0) {
        label.innerHTML = `<span style="color: var(--text-primary); font-weight: 600;">SELECTED: ${escapeHtml(input.files[0].name.toUpperCase())}</span><span class="sub-text">[READY FOR SANDBOX ISOLATION & AGGREGATION]</span>`;
    }
}

function updateTimeEstimate(val) {
    const rounds = Math.max(parseInt(val, 10) || 1, 1);
    const minSec = Math.max(rounds * 10, 5);
    const maxSec = Math.max(rounds * 16, 15);
    const html = `EST. RUNTIME: <strong>~${minSec}–${maxSec}s</strong> (${rounds > 1 ? '~10-15s/round' : 'single round'})`;
    const g = document.getElementById('time-est-git'); if (g) g.innerHTML = html;
    const z = document.getElementById('time-est-zip'); if (z) z.innerHTML = html;
}

// ==========================================
// SUBMISSION
// ==========================================
async function submitGit() {
    const url = document.getElementById('git-url').value.trim();
    if (!url) { alert('Please specify a valid Git repository URI'); return; }
    currentRounds = parseInt(document.getElementById('n-rounds-git').value || 3, 10);
    const fd = new FormData();
    fd.append('repo_url', url);
    fd.append('n_rounds', currentRounds);
    startSimulation(fetch('/api/submit_git', { method: 'POST', body: fd }));
}

async function submitZip() {
    const fileInput = document.getElementById('zip-file');
    if (!fileInput.files || !fileInput.files[0]) { alert('Please select or deposit a ZIP archive'); return; }
    currentRounds = parseInt(document.getElementById('n-rounds-zip').value || 3, 10);
    const fd = new FormData();
    fd.append('file', fileInput.files[0]);
    fd.append('n_rounds', currentRounds);
    startSimulation(fetch('/api/submit_zip', { method: 'POST', body: fd }));
}

async function startSimulation(fetchPromise) {
    setAppView('console');
    document.getElementById('input-section').classList.add('hidden');
    document.getElementById('dashboard-section').classList.remove('hidden');
    document.getElementById('loading-bar-container').classList.remove('hidden');
    document.getElementById('log-output').innerHTML = '';
    document.getElementById('vuln-section').classList.add('hidden');
    document.getElementById('remediation-section').classList.add('hidden');
    document.getElementById('round-history-section').classList.add('hidden');

    const statusBadge = document.getElementById('sim-status-badge');
    statusBadge.textContent = 'EXECUTING EPISODE';
    statusBadge.className = 'badge badge-high';

    simulationStartTime = Date.now();
    const estSec = Math.max(currentRounds * 14, 15);
    const estElem = document.getElementById('est-total-time');
    if (estElem) estElem.textContent = `~${estSec}s`;

    if (stopwatchInterval) clearInterval(stopwatchInterval);
    const timerElem = document.getElementById('elapsed-timer');
    if (timerElem) timerElem.textContent = '00:00';
    stopwatchInterval = setInterval(() => {
        const totalSec = Math.floor((Date.now() - simulationStartTime) / 1000);
        const mins = Math.floor(totalSec / 60).toString().padStart(2, '0');
        const secs = (totalSec % 60).toString().padStart(2, '0');
        if (timerElem) timerElem.textContent = `${mins}:${secs}`;
    }, 1000);

    displayedLogs = 0;
    try {
        const res = await fetchPromise;
        const data = await res.json();
        currentSimId = data.sim_id;
        startPolling();
    } catch (err) {
        console.error('Simulation invocation error:', err);
        stopTimers();
        document.getElementById('loading-bar-container').classList.add('hidden');
        const badge = document.getElementById('sim-status-badge');
        badge.textContent = 'BACKEND OFFLINE';
        badge.className = 'badge badge-critical';
        appendLog('Could not reach the A.D.A.P.T. backend. Live runs need the local engine running (uvicorn ui.app:app). Use LIVE DEMO to replay a captured run.');
    }
}

// ==========================================
// POLLING (chained setTimeout, no overlap)
// ==========================================
function startPolling() {
    polling = true;
    const tick = async () => {
        if (!polling || !currentSimId) return;
        try {
            const res = await fetch(`/api/status/${currentSimId}`);
            if (res.ok) {
                const data = await res.json();
                updateTelemetryLogs(data.logs || []);
                if (data.status === 'completed' || data.status === 'error') {
                    polling = false;
                    stopTimers();
                    document.getElementById('loading-bar-container').classList.add('hidden');
                    const badge = document.getElementById('sim-status-badge');
                    if (data.status === 'completed') {
                        badge.textContent = 'EPISODE ARBITRATED';
                        badge.className = 'badge badge-success';
                        if (data.result) displayResults(data.result, { allowSaveDemo: true });
                    } else {
                        badge.textContent = 'ENGINE FAULT';
                        badge.className = 'badge badge-critical';
                    }
                    return;
                }
            }
        } catch (err) {
            console.error('Telemetry polling exception:', err);
        }
        if (polling) pollTimer = setTimeout(tick, 1200);
    };
    tick();
}

function stopTimers() {
    polling = false;
    if (pollTimer) { clearTimeout(pollTimer); pollTimer = null; }
    if (stopwatchInterval) { clearInterval(stopwatchInterval); stopwatchInterval = null; }
}

function appendLog(text, forceHighlight) {
    const container = document.getElementById('log-output');
    const line = document.createElement('div');
    line.className = 'log-entry';
    const now = new Date();
    const timeStr = `${now.getHours().toString().padStart(2,'0')}:${now.getMinutes().toString().padStart(2,'0')}:${now.getSeconds().toString().padStart(2,'0')}.${Math.floor(now.getMilliseconds()/10).toString().padStart(2,'0')}`;
    const hl = forceHighlight || /PASS|BLOCK|PIVOT|completed|White Team|objective/i.test(text);
    line.innerHTML = `<span class="log-prefix">[${timeStr}]</span><span class="log-content ${hl ? 'highlight' : ''}">${escapeHtml(text)}</span>`;
    container.appendChild(line);
    container.scrollTop = container.scrollHeight;
}

function updateTelemetryLogs(logs) {
    for (let i = displayedLogs; i < logs.length; i++) appendLog(logs[i]);
    displayedLogs = logs.length;
    const cb = document.getElementById('log-count');
    if (cb) cb.textContent = `${displayedLogs} EVENTS`;
}

// ==========================================
// RESULTS
// ==========================================
function displayResults(result, opts) {
    opts = opts || {};
    document.getElementById('stat-tested').textContent = result.techniques_tested || 0;
    document.getElementById('stat-passed').textContent = result.passed || 0;
    document.getElementById('stat-blocked').textContent = result.blocked || 0;

    const execTime = result.elapsed_time ? Number(result.elapsed_time).toFixed(1)
        : ((Date.now() - (simulationStartTime || Date.now())) / 1000).toFixed(1);
    const timeElem = document.getElementById('stat-time');
    if (timeElem) timeElem.textContent = `${execTime}s`;
    const timeSub = document.getElementById('stat-time-sub');
    if (timeSub) {
        const perRound = (Number(execTime) / Math.max(result.techniques_tested || 1, 1)).toFixed(1);
        timeSub.textContent = `~${perRound}s / round`;
    }

    const usage = result.token_usage || {};
    const tokEl = document.getElementById('stat-tokens');
    if (tokEl) tokEl.textContent = (usage.total_tokens || 0).toLocaleString();

    // Graph vs chart
    const cfgImg = document.getElementById('cfg-graph-img');
    const chartContainer = document.getElementById('chart-container');
    const vizMeta = document.getElementById('viz-meta');
    if (result.graph_url) {
        cfgImg.onerror = () => { cfgImg.classList.add('hidden'); chartContainer.classList.remove('hidden'); vizMeta.textContent = 'RED vs BLUE · ENGAGEMENT OUTCOME'; renderOutcomeViz(result); };
        cfgImg.src = result.graph_url + (result.graph_url.indexOf('data:') === 0 ? '' : ('?t=' + Date.now()));
        cfgImg.classList.remove('hidden');
        chartContainer.classList.add('hidden');
        vizMeta.textContent = 'CONTROL FLOW GRAPH (AST/CFG)';
    } else {
        cfgImg.classList.add('hidden');
        chartContainer.classList.remove('hidden');
        vizMeta.textContent = 'RED vs BLUE · ENGAGEMENT OUTCOME';
        renderOutcomeViz(result);
    }

    // Vulnerabilities
    const vulns = result.vulnerabilities_found || [];
    const vulnSection = document.getElementById('vuln-section');
    const vulnTableBody = document.getElementById('vuln-table-body');
    const vulnCounter = document.getElementById('vuln-count-tag');
    vulnSection.classList.remove('hidden');
    vulnTableBody.innerHTML = '';
    const confirmedCount = vulns.filter(v => v.confirmed).length;
    vulnCounter.textContent = `${vulns.length} FINDINGS · ${confirmedCount} CONFIRMED`;
    if (vulns.length === 0) {
        vulnTableBody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:2rem;">No findings. No adversarial attempt succeeded within RoE constraints.</td></tr>`;
    } else {
        vulns.forEach(v => {
            const sev = (v.severity || 'HIGH').toUpperCase();
            const badgeClass = sev === 'CRITICAL' ? 'badge-critical' : (sev === 'HIGH' ? 'badge-high' : 'badge-medium');
            const cvss = v.cvss_score ? Number(v.cvss_score).toFixed(1) : '—';
            const kind = v.confirmed ? '<span class="badge badge-critical">CONFIRMED</span>' : '<span class="badge badge-medium">STATIC HINT</span>';
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td style="font-family:var(--font-mono);font-weight:500;">${escapeHtml(v.type)} ${kind}</td>
                <td style="font-family:var(--font-mono);color:var(--text-secondary);font-size:0.78rem;">${escapeHtml(v.path || 'Target')}</td>
                <td><span class="badge badge-medium">${escapeHtml(v.cwe_id || '—')}</span></td>
                <td><span class="badge ${badgeClass}">${cvss}</span></td>
                <td><span class="badge ${badgeClass}">${sev}</span></td>`;
            vulnTableBody.appendChild(tr);
        });
    }

    // Remediations + detection rules
    const remSection = document.getElementById('remediation-section');
    const remContainer = document.getElementById('remediation-container');
    remContainer.innerHTML = '';
    const remediations = (result.remediations || []).filter(d => (d || '').trim());
    const snortRules = (result.snort_rules || []).filter(s => (s || '').trim());
    const yaraRules = [];
    (result.history || []).forEach(h => { if (h.blue && h.blue.yara) yaraRules.push(h.blue.yara); });

    if (remediations.length || snortRules.length || yaraRules.length) {
        remSection.classList.remove('hidden');
        remediations.forEach((diff, idx) => remContainer.appendChild(makeCodeBlock(`PATCH MANIFEST #${idx + 1} — AUTONOMOUS REMEDIATION DIFF`, diff, true)));
        yaraRules.forEach((y, idx) => remContainer.appendChild(makeCodeBlock(`YARA DETECTION RULE #${idx + 1}`, y, false)));
        snortRules.forEach((s, idx) => remContainer.appendChild(makeCodeBlock(`SNORT / SURICATA RULE #${idx + 1}`, s, false)));
    }

    // Round history
    const history = result.history || [];
    const histSection = document.getElementById('round-history-section');
    const histTableBody = document.getElementById('round-table-body');
    if (history.length) {
        histSection.classList.remove('hidden');
        histTableBody.innerHTML = '';
        history.forEach(h => {
            const verd = h.verdict || 'PIVOT';
            const vb = verd === 'PASS' ? 'badge-success' : (verd === 'BLOCK' ? 'badge-critical' : 'badge-high');
            const redDesc = h.red ? `${h.red.technique_id || ''} ${h.red.technique || ''}${h.red.model ? ' · ' + h.red.model : ''}` : 'Adversarial Scan';
            const blueDesc = h.blue ? (h.blue.patch_file && h.blue.patch_file !== 'unknown' ? `Patch: ${h.blue.patch_file}` : 'Defensive synthesis') : 'Defensive Analysis';
            const tr = document.createElement('tr');
            tr.innerHTML = `
                <td style="font-family:var(--font-mono);font-weight:600;">ROUND ${h.round}</td>
                <td style="font-family:var(--font-mono);font-size:0.78rem;">${escapeHtml(redDesc)}</td>
                <td style="font-family:var(--font-mono);font-size:0.78rem;">${escapeHtml(blueDesc)}</td>
                <td><span class="badge ${vb}">${verd}</span></td>
                <td style="color:var(--text-secondary);font-size:0.75rem;">${escapeHtml(h.reason || '')}</td>`;
            histTableBody.appendChild(tr);
        });
    }

    if (opts.allowSaveDemo && backendLive) ensureSaveDemoButton();
}

function makeCodeBlock(header, body, isDiff) {
    const block = document.createElement('div');
    block.className = 'diff-container';
    let html = `<span class="diff-line-header">// ${escapeHtml(header)}</span>`;
    (body || '').split('\n').forEach(line => {
        if (isDiff && line.startsWith('+') && !line.startsWith('+++')) html += `<span class="diff-line-add">${escapeHtml(line)}</span>`;
        else if (isDiff && line.startsWith('-') && !line.startsWith('---')) html += `<span class="diff-line-del">${escapeHtml(line)}</span>`;
        else html += `<span>${escapeHtml(line)}</span><br>`;
    });
    block.innerHTML = html;
    return block;
}

// Red-vs-Blue engagement panel. Unlike the old verdict doughnut (which showed a
// single solid ring whenever every round shared a verdict), this stays
// informative at any scale: it separates the two outcomes a PASS depends on --
// did RED land an exploit, and did BLUE's patch verify -- as independent rates,
// then lists each round as RED -> BLUE -> verdict. Fully inline-styled so it
// renders identically no matter which stylesheet hosts it.
function renderOutcomeViz(result) {
    const host = document.getElementById('chart-container');
    if (!host) return;
    if (resultsChartInstance) { try { resultsChartInstance.destroy(); } catch (e) {} resultsChartInstance = null; }

    const truthy = v => v === true || v === 1 || v === 'True' || v === 'true';
    const history = result.history || [];
    let breaches = 0, patches = 0, verified = 0;
    const rows = history.map(h => {
        const r = truthy(h.red && h.red.success);
        const b = truthy(h.blue && h.blue.success);
        if (r) breaches++;
        if (b) patches++;
        if (r && b) verified++;
        return { n: h.round, r, b, verdict: (h.verdict || 'PIVOT').toUpperCase() };
    });
    let rounds = rows.length || result.techniques_tested || 0;
    if (!rows.length) {
        // No per-round detail (e.g. a run still streaming) -> fall back to the
        // arbitration tallies so the panel is never blank or misleading.
        verified = result.passed || 0;
        patches = result.passed || 0;
        breaches = (result.passed || 0) + (result.pivoted || 0);
        rounds = result.techniques_tested || (verified + (result.blocked || 0) + (result.pivoted || 0)) || 0;
    }
    const pct = n => rounds ? Math.round((n / rounds) * 100) : 0;
    const RED = '#E34D52', GREEN = '#48B982', AMBER = '#C7923E';
    const vColor = v => v === 'PASS' ? GREEN : (v === 'BLOCK' ? RED : AMBER);

    const gauge = (label, n, color) => `
      <div style="margin-bottom:14px;">
        <div style="display:flex;justify-content:space-between;align-items:baseline;font-family:'IBM Plex Mono',monospace;font-size:10.5px;letter-spacing:.05em;color:#969CA4;margin-bottom:6px;">
          <span>${label}</span><span style="color:#E6E8EB;font-weight:600;">${n}/${rounds} · ${pct(n)}%</span>
        </div>
        <div style="height:8px;background:rgba(255,255,255,0.06);border-radius:2px;overflow:hidden;">
          <div style="height:100%;width:${pct(n)}%;background:${color};border-radius:2px;transition:width .6s ease;"></div>
        </div>
      </div>`;

    const chip = (on, label, color) => `
      <span style="font-family:'IBM Plex Mono',monospace;font-size:9.5px;letter-spacing:.04em;font-weight:600;padding:3px 8px;border-radius:2px;border:1px solid ${on ? color : 'rgba(255,255,255,0.12)'};color:${on ? '#0B0C0E' : '#5F656F'};background:${on ? color : 'transparent'};">${label} ${on ? '✓' : '✗'}</span>`;

    const roundRows = rows.map(row => `
      <div style="display:flex;align-items:center;gap:8px;padding:5px 0;border-top:1px solid rgba(255,255,255,0.05);">
        <span style="font-family:'IBM Plex Mono',monospace;font-size:10px;color:#969CA4;width:30px;flex:none;">R${row.n}</span>
        ${chip(row.r, 'RED', RED)}
        <span style="color:#5F656F;font-size:11px;">→</span>
        ${chip(row.b, 'BLUE', GREEN)}
        <span style="margin-left:auto;font-family:'IBM Plex Mono',monospace;font-size:9.5px;font-weight:700;letter-spacing:.08em;color:${vColor(row.verdict)};">${row.verdict}</span>
      </div>`).join('');

    host.innerHTML = `
      <div style="width:100%;height:100%;overflow:auto;padding:6px 8px;box-sizing:border-box;text-align:left;">
        <div style="display:flex;align-items:baseline;gap:12px;">
          <span style="font-family:'IBM Plex Mono',monospace;font-size:34px;font-weight:700;color:${GREEN};line-height:1;">${verified}<span style="color:#5F656F;font-size:19px;"> / ${rounds}</span></span>
          <span style="font-family:'IBM Plex Mono',monospace;font-size:10px;letter-spacing:.12em;color:#969CA4;line-height:1.3;">ROUNDS<br>VERIFIED&nbsp;PASS</span>
        </div>
        <div style="font-family:'IBM Plex Mono',monospace;font-size:9.5px;color:#5F656F;margin:9px 0 16px;line-height:1.5;">A round PASSes only when Red lands an exploit <span style="color:${GREEN};">AND</span> Blue's patch verifies.</div>
        ${gauge('RED TEAM · breach rate', breaches, RED)}
        ${gauge('BLUE TEAM · remediation rate', patches, GREEN)}
        ${rows.length ? `<div style="margin-top:14px;">${roundRows}</div>` : ''}
      </div>`;
}

// ==========================================
// LIVE DEMO (replay a captured real run)
// ==========================================
async function loadDemo() {
    setAppView('console');
    document.getElementById('input-section').classList.add('hidden');
    document.getElementById('dashboard-section').classList.remove('hidden');
    document.getElementById('log-output').innerHTML = '';
    document.getElementById('vuln-section').classList.add('hidden');
    document.getElementById('remediation-section').classList.add('hidden');
    document.getElementById('round-history-section').classList.add('hidden');
    document.getElementById('loading-bar-container').classList.remove('hidden');
    displayedLogs = 0;

    const badge = document.getElementById('sim-status-badge');
    badge.textContent = 'REPLAYING CAPTURED RUN';
    badge.className = 'badge badge-high';

    let snapshot = null;
    for (const url of ['/static/demo_report.json', '/api/demo']) {
        try {
            const res = await fetch(url);
            if (res.ok) { snapshot = await res.json(); break; }
        } catch (e) { /* try next */ }
    }
    document.getElementById('loading-bar-container').classList.add('hidden');
    if (!snapshot || !snapshot.result) {
        badge.textContent = 'NO DEMO CAPTURED';
        badge.className = 'badge badge-critical';
        appendLog('No captured demo run found. Run one real episode on the local engine, then POST /api/save_demo/<sim_id> and copy data/demo_report.json to ui/static/demo_report.json.');
        return;
    }

    const result = snapshot.result;
    const logs = snapshot.logs || [];
    appendLog(`Captured run · real wall-clock time ${result.elapsed_time}s · ${(result.token_usage || {}).total_tokens || 0} tokens`, true);

    // Stream the real logs quickly so the demo feels live.
    let i = 0;
    const step = () => {
        if (i < logs.length) {
            appendLog(logs[i]); i++;
            setTimeout(step, 180);
        } else {
            badge.textContent = 'EPISODE ARBITRATED (DEMO)';
            badge.className = 'badge badge-success';
            displayResults(result, { allowSaveDemo: false });
            if (snapshot.live_attack) renderLiveEvidence(snapshot.live_attack);
        }
    };
    step();
}

function renderLiveEvidence(d) {
    if (!d) return;
    const badge = document.getElementById('sim-status-badge');
    if (d.error) {
        if (badge) { badge.textContent = 'LIVE ATTACK UNAVAILABLE'; badge.className = 'badge badge-critical'; }
        appendLog('Live attack unavailable: ' + d.error);
        return;
    }
    appendLog('LIVE SQL-INJECTION vs DVWA (' + d.target + ')', true);
    appendLog('Payload: ' + d.payload, true);
    appendLog('Baseline (id=1): ' + d.baseline_rows + ' record(s).');
    appendLog('Attack: ' + d.attack_rows + ' record(s) returned.', true);
    appendLog(d.exploited ? 'EXPLOITED - full user table leaked over HTTP.' : 'Not exploited.', true);
    appendLog('Secure-mode re-test (prepared statement): ' + d.secure_mode_rows + ' record(s).');
    appendLog(d.defended_by_secure_mode ? 'DEFENDED - the same payload is blocked when fixed.' : 'Still vulnerable in secure mode.', true);
    const remSection = document.getElementById('remediation-section');
    const remContainer = document.getElementById('remediation-container');
    if (remSection && remContainer) {
        remSection.classList.remove('hidden');
        const body =
            'Target:            ' + d.target + '\n' +
            'Payload:           ' + d.payload + '\n' +
            'Baseline rows:     ' + d.baseline_rows + '\n' +
            'Attack rows:       ' + d.attack_rows + '   => ' + (d.exploited ? 'EXPLOITED' : 'not exploited') + '\n' +
            'Secure-mode rows:  ' + d.secure_mode_rows + '   => ' + (d.defended_by_secure_mode ? 'DEFENDED' : 'still vulnerable');
        remContainer.appendChild(makeCodeBlock('LIVE ATTACK EVIDENCE - REAL HTTP TRAFFIC AGAINST DVWA', body, false));
    }
    if (badge) {
        badge.textContent = (d.exploited && d.defended_by_secure_mode) ? 'LIVE: EXPLOITED to DEFENDED' : 'LIVE ATTACK COMPLETE';
        badge.className = 'badge badge-success';
    }
}

async function liveAttack() {
    setAppView('console');
    document.getElementById('input-section').classList.add('hidden');
    document.getElementById('dashboard-section').classList.remove('hidden');
    document.getElementById('log-output').innerHTML = '';
    document.getElementById('vuln-section').classList.add('hidden');
    document.getElementById('round-history-section').classList.add('hidden');
    document.getElementById('remediation-section').classList.add('hidden');
    document.getElementById('remediation-container').innerHTML = '';
    displayedLogs = 0;
    const badge = document.getElementById('sim-status-badge');
    badge.textContent = 'LIVE ATTACK IN PROGRESS'; badge.className = 'badge badge-high';
    appendLog('Launching real SQL-injection against DVWA at http://localhost:8082 ...', true);
    let data;
    try {
        const res = await fetch('/api/live_dvwa');
        data = await res.json();
    } catch (e) {
        badge.textContent = 'BACKEND OFFLINE'; badge.className = 'badge badge-critical';
        appendLog('Live attack needs the local backend (uvicorn ui.app:app) and DVWA on :8082.');
        return;
    }
    renderLiveEvidence(data);
    if (!data.error) {
        const set = (id, v) => { const e = document.getElementById(id); if (e) e.textContent = v; };
        set('stat-tested', '1'); set('stat-passed', data.exploited ? '1' : '0'); set('stat-blocked', data.defended_by_secure_mode ? '1' : '0');
        document.getElementById('cfg-graph-img').classList.add('hidden');
        document.getElementById('chart-container').classList.remove('hidden');
        document.getElementById('viz-meta').textContent = 'LIVE ATTACK OUTCOME';
        const exploited = !!data.exploited, defended = !!data.defended_by_secure_mode;
        renderOutcomeViz({
            techniques_tested: 1,
            passed: (exploited && defended) ? 1 : 0,
            blocked: (!exploited && defended) ? 1 : 0,
            pivoted: (exploited && !defended) ? 1 : 0,
            history: [{
                round: 1,
                red: { success: exploited },
                blue: { success: defended },
                verdict: (exploited && defended) ? 'PASS' : (defended ? 'BLOCK' : 'PIVOT')
            }]
        });
    }
}

function ensureSaveDemoButton() {
    const dl = document.getElementById('btn-download');
    if (!dl || document.getElementById('btn-save-demo')) return;
    const btn = document.createElement('button');
    btn.id = 'btn-save-demo';
    btn.className = 'btn-action';
    btn.textContent = 'FREEZE AS DEMO';
    btn.onclick = saveAsDemo;
    dl.parentElement.appendChild(btn);
}

async function saveAsDemo() {
    if (!currentSimId) return;
    try {
        const res = await fetch(`/api/save_demo/${currentSimId}`, { method: 'POST' });
        const data = await res.json();
        if (data.saved) appendLog('Saved this run as the demo report (' + data.path + '). Copy it to ui/static/demo_report.json for the hosted site.', true);
        else appendLog('Could not save demo: ' + (data.error || 'unknown'), true);
    } catch (e) {
        appendLog('Save demo failed: ' + e, true);
    }
}

// ==========================================
// UTILITY
// ==========================================
function resetUI() {
    stopTimers();
    const timerElem = document.getElementById('elapsed-timer');
    if (timerElem) timerElem.textContent = '00:00';
    currentSimId = null;
    displayedLogs = 0;
    if (resultsChartInstance) { resultsChartInstance.destroy(); resultsChartInstance = null; }
    document.getElementById('dashboard-section').classList.add('hidden');
    document.getElementById('input-section').classList.remove('hidden');
    document.getElementById('git-url').value = '';
    document.getElementById('zip-file').value = '';
    const sd = document.getElementById('btn-save-demo'); if (sd) sd.remove();
    const label = document.getElementById('file-label');
    label.innerHTML = `<span>CLICK TO SELECT OR DEPOSIT TARGET ARCHIVE (.ZIP)</span><span class="sub-text">[MAX SIZE: 100MB // AUTOMATIC RECONNAISSANCE]</span>`;
}

function downloadReport() {
    if (currentSimId) window.location.href = `/api/download_report/${currentSimId}`;
    else alert('No completed episode to export.');
}

function escapeHtml(string) {
    if (string === 0) return '0';
    if (!string) return '';
    return String(string)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#039;');
}
