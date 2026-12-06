"""Ephemeral per-target Docker runner and generic live HTTP exploit/re-test verifier.

Allows A.D.A.P.T. to boot arbitrary uploaded repos (Python/Flask/FastAPI, Node/Express,
PHP, static web, or repos with a Dockerfile) inside an isolated, resource-capped Docker
container on an ephemeral localhost port, discover HTTP routes from source, fire real
multi-vector payloads (SQLi, XSS, Command Injection, Path Traversal), apply Blue Team
patches, and re-test to verify remediation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import glob
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


_ROUTE_PATTERNS = (
    re.compile(r"""@(?:app|router|bp)\.(?:route|get|post|put|delete)\(\s*['"](/[^'"]*)['"]"""),
    re.compile(r"""(?:app|router)\.(?:get|post|use)\(\s*['"](/[^'"]*)['"]"""),
)
_PARAM_PATTERNS = (
    re.compile(r"""request\.(?:args|form|values|json)\.get\(\s*['"]([a-zA-Z0-9_]+)['"]"""),
    re.compile(r"""request\.(?:args|form)\[\s*['"]([a-zA-Z0-9_]+)['"]\s*\]"""),
    re.compile(r"""req\.(?:query|body|params)\.([a-zA-Z0-9_]+)"""),
    re.compile(r"""\$_(?:GET|POST|REQUEST)\[\s*['"]([a-zA-Z0-9_]+)['"]\s*\]"""),
    re.compile(r"""<input[^>]+name=['"]([a-zA-Z0-9_]+)['"]""", re.IGNORECASE),
)

_PAYLOADS: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    "sqli": [
        ("' OR '1'='1", re.compile(r"(sql syntax|sqlite|mysql|postgresql|odbc|ora-\d+|unclosed quotation|syntax error)", re.I)),
    ],
    "xss": [
        ("<script>alert(1)</script>", re.compile(r"<script>alert\(1\)</script>", re.I)),
    ],
    "cmdi": [
        ("; id", re.compile(r"uid=\d+\([^)]+\)")),
    ],
    "traversal": [
        ("../../../../etc/passwd", re.compile(r"root:.*:0:0:")),
    ],
}


@dataclass
class TargetContainer:
    """Handle for an ephemeral target container."""
    container_id: str
    base_url: str
    stack: str
    internal_port: int
    image_tag: str | None = None


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        r = subprocess.run(["docker", "info"], capture_output=True, text=True, timeout=5)
        return r.returncode == 0
    except Exception:
        return False


def _detect_entrypoint(root_dir: str, stack: str) -> tuple[str | None, int]:
    """Return (start_command, internal_port) for the target repo."""
    if stack == "python":
        for name in ("app.py", "main.py", "server.py", "run.py"):
            if os.path.isfile(os.path.join(root_dir, name)):
                txt = open(os.path.join(root_dir, name), encoding="utf-8", errors="ignore").read()
                port_m = re.search(r"port\s*=\s*(\d{2,5})", txt)
                port = int(port_m.group(1)) if port_m else 5000
                if "FastAPI(" in txt:
                    mod = os.path.splitext(name)[0]
                    return f"pip install --no-cache-dir -q fastapi uvicorn; uvicorn {mod}:app --host 0.0.0.0 --port {port}", port
                return f"python {name}", port
    elif stack == "node":
        pkg_path = os.path.join(root_dir, "package.json")
        if os.path.isfile(pkg_path):
            return "npm install --omit=dev --silent && npm start", 3000
        for name in ("index.js", "server.js", "app.js"):
            if os.path.isfile(os.path.join(root_dir, name)):
                return f"node {name}", 3000
    elif stack == "php":
        return None, 80
    elif stack == "web":
        return "python -m http.server 8000", 8000
    return None, 8000


def start_target_container(
    root_dir: str,
    stack: str,
    sim_id: str,
    timeout_s: int = 45,
) -> TargetContainer | None:
    """Build/start an isolated Docker container for `root_dir` on an ephemeral port."""
    if not _docker_available():
        return None

    abs_root = os.path.abspath(root_dir)
    dockerfile = os.path.join(abs_root, "Dockerfile")
    cid = ""
    image_tag: str | None = None
    internal_port = 8000

    try:
        if os.path.isfile(dockerfile):
            df_txt = open(dockerfile, encoding="utf-8", errors="ignore").read()
            m = re.search(r"^\s*EXPOSE\s+(\d+)", df_txt, re.MULTILINE | re.IGNORECASE)
            internal_port = int(m.group(1)) if m else 8000
            image_tag = f"adapt-target-{sim_id.lower()}"
            bld = subprocess.run(
                ["docker", "build", "-t", image_tag, "."],
                cwd=abs_root, capture_output=True, text=True, timeout=180,
            )
            if bld.returncode != 0:
                return None
            cmd = [
                "docker", "run", "-d", "--rm",
                "--memory=512m", "--cpus=1",
                "-p", f"127.0.0.1:0:{internal_port}",
                image_tag,
            ]
        else:
            start_cmd, internal_port = _detect_entrypoint(abs_root, stack)
            if stack == "php":
                cmd = [
                    "docker", "run", "-d", "--rm",
                    "--memory=512m", "--cpus=1",
                    "-p", "127.0.0.1:0:80",
                    "-v", f"{abs_root}:/var/www/html:rw",
                    "php:8.2-apache",
                ]
            elif stack == "python" and start_cmd:
                req = "pip install --no-cache-dir -q -r requirements.txt && " if os.path.isfile(os.path.join(abs_root, "requirements.txt")) else ""
                cmd = [
                    "docker", "run", "-d", "--rm",
                    "--memory=512m", "--cpus=1",
                    "-p", f"127.0.0.1:0:{internal_port}",
                    "-v", f"{abs_root}:/app:rw", "-w", "/app",
                    "python:3.11-slim",
                    "sh", "-c", f"{req}{start_cmd}",
                ]
            elif stack == "node" and start_cmd:
                cmd = [
                    "docker", "run", "-d", "--rm",
                    "--memory=512m", "--cpus=1",
                    "-p", f"127.0.0.1:0:{internal_port}",
                    "-v", f"{abs_root}:/app:rw", "-w", "/app",
                    "node:20-slim",
                    "sh", "-c", start_cmd,
                ]
            elif stack == "web" and start_cmd:
                cmd = [
                    "docker", "run", "-d", "--rm",
                    "--memory=256m", "--cpus=0.5",
                    "-p", "127.0.0.1:0:8000",
                    "-v", f"{abs_root}:/app:ro", "-w", "/app",
                    "python:3.11-alpine",
                    "sh", "-c", start_cmd,
                ]
            else:
                return None

        run_proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if run_proc.returncode != 0:
            return None
        cid = run_proc.stdout.strip()

        port_proc = subprocess.run(
            ["docker", "port", cid, str(internal_port)],
            capture_output=True, text=True, timeout=10,
        )
        if port_proc.returncode != 0 or ":" not in port_proc.stdout:
            stop_target_container(TargetContainer(cid, "", stack, internal_port, image_tag))
            return None
        host_port = port_proc.stdout.strip().splitlines()[0].rsplit(":", 1)[-1]
        base_url = f"http://127.0.0.1:{host_port}"

        deadline = time.time() + timeout_s
        while time.time() < deadline:
            try:
                urllib.request.urlopen(base_url + "/", timeout=2)
                return TargetContainer(cid, base_url, stack, internal_port, image_tag)
            except urllib.error.HTTPError:
                return TargetContainer(cid, base_url, stack, internal_port, image_tag)
            except Exception:
                time.sleep(0.8)

        stop_target_container(TargetContainer(cid, base_url, stack, internal_port, image_tag))
        return None
    except Exception:
        if cid != "" or image_tag is not None:
            stop_target_container(TargetContainer(cid, "", stack, internal_port, image_tag))
        return None


def stop_target_container(tc: TargetContainer | None) -> None:
    if not tc:
        return
    if tc.container_id:
        subprocess.run(["docker", "rm", "-f", tc.container_id], capture_output=True, timeout=15)
    if tc.image_tag:
        subprocess.run(["docker", "rmi", "-f", tc.image_tag], capture_output=True, timeout=15)


def discover_routes_and_params(root_dir: str) -> tuple[list[str], list[str]]:
    """Extract candidate HTTP routes and parameter names from source files."""
    routes: list[str] = ["/"]
    params: list[str] = []
    for ext in ("*.py", "*.js", "*.ts", "*.php", "*.html"):
        for fp in glob.glob(os.path.join(root_dir, "**", ext), recursive=True):
            rel = os.path.relpath(fp, root_dir).replace("\\", "/")
            if ext == "*.php" and not rel.startswith("vendor/"):
                routes.append("/" + rel)
            try:
                txt = open(fp, encoding="utf-8", errors="ignore").read(32000)
            except Exception:
                continue
            for pat in _ROUTE_PATTERNS:
                for m in pat.finditer(txt):
                    r = m.group(1)
                    if "<" not in r and ":" not in r and r not in routes:
                        routes.append(r)
            for pat in _PARAM_PATTERNS:
                for m in pat.finditer(txt):
                    p = m.group(1)
                    if p not in params:
                        params.append(p)
    for fallback_p in ("id", "q", "query", "search", "name", "user", "cmd", "file"):
        if fallback_p not in params:
            params.append(fallback_p)
    return routes[:10], params[:8]


def _http_get(url: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return resp.status, resp.read(32768).decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as e:
        body = e.read(32768).decode("utf-8", errors="ignore") if e.fp else ""
        return e.code, body
    except Exception:
        return 0, ""


def probe_live_target(
    base_url: str,
    root_dir: str,
    objective: str = "",
) -> dict[str, Any]:
    """Fire benign baseline + multi-vector payloads against discovered routes."""
    routes, params = discover_routes_and_params(root_dir)
    low = objective.lower()
    order = ["sqli", "xss", "cmdi", "traversal"]
    if "cross-site" in low or "xss" in low:
        order = ["xss", "sqli", "cmdi", "traversal"]
    elif "command" in low:
        order = ["cmdi", "sqli", "xss", "traversal"]

    findings: list[dict[str, Any]] = []
    for route in routes[:6]:
        for param in params[:4]:
            base_status, base_body = _http_get(f"{base_url}{route}?{param}=test")
            if base_status == 0:
                continue
            for kind in order:
                for payload, indicator in _PAYLOADS[kind]:
                    qs = urllib.parse.urlencode({param: payload})
                    st, body = _http_get(f"{base_url}{route}?{param}={urllib.parse.quote(payload)}")
                    matched = bool(indicator.search(body)) and not indicator.search(base_body)
                    sqli_500 = (kind == "sqli" and st >= 500 and base_status < 500)
                    if matched or sqli_500:
                        findings.append({
                            "kind": kind,
                            "route": route,
                            "param": param,
                            "payload": payload,
                            "baseline_status": base_status,
                            "attack_status": st,
                            "exploited": True,
                        })
                        return {
                            "target": base_url,
                            "mode": "generic_container",
                            "route": route,
                            "param": param,
                            "kind": kind,
                            "payload": payload,
                            "baseline_status": base_status,
                            "attack_status": st,
                            "exploited": True,
                            "defended_by_patch": False,
                            "findings": findings,
                        }
    return {
        "target": base_url,
        "mode": "generic_container",
        "routes_tested": len(routes),
        "exploited": False,
        "defended_by_patch": True,
        "findings": findings,
    }


def run_live_target_cycle(
    root_dir: str,
    stack: str,
    sim_id: str,
    objective: str = "",
    patches: list[dict[str, str]] | None = None,
) -> dict[str, Any] | None:
    """Boot an isolated container for `root_dir`, probe live, apply patches, and re-test."""
    tc = start_target_container(root_dir, stack, sim_id)
    if tc is None:
        return None
    try:
        before = probe_live_target(tc.base_url, root_dir, objective)
        if not before.get("exploited") or not patches:
            return before

        # Try applying Blue Team's synthesized patches to the target files and re-testing.
        from adapt.orchestrator import _apply_unified_diff

        applied_any = False
        for p in patches:
            rel = (p.get("file_path") or "").lstrip("/\\")
            diff = p.get("diff") or ""
            if not rel or not diff:
                continue
            target_file = os.path.join(root_dir, rel)
            if not os.path.isfile(target_file):
                continue
            orig = open(target_file, encoding="utf-8", errors="ignore").read()
            patched = _apply_unified_diff(orig, diff)
            if patched and patched != orig:
                with open(target_file, "w", encoding="utf-8") as fh:
                    fh.write(patched)
                applied_any = True

        if not applied_any:
            return before

        if stack != "php":
            stop_target_container(tc)
            tc = start_target_container(root_dir, stack, f"{sim_id}-patched")
            if tc is None:
                return before

        after = probe_live_target(tc.base_url, root_dir, objective)
        before["defended_by_patch"] = not after.get("exploited", False)
        before["after_patch"] = after
        return before
    finally:
        stop_target_container(tc)
