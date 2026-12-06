"""Live, reversible verification that a synthesized patch actually closes a breach.

This is the gold-standard check behind an honest PASS. It takes a Blue-Team
patch, applies it to the file inside the RUNNING DVWA container, re-fires the
real SQL-injection, and decides from live row counts whether the breach is now
closed -- then ALWAYS restores the original file so the container is left exactly
as it was. It upgrades a PASS from "DVWA's own secure mode blocks it" to
"our generated patch provably closes the breach".

Safety: every mutation is wrapped so the original file is restored in a finally
block, and the restore is verified by reading the file back. If the container or
docker is unavailable, verification is skipped (returns closed=None) and nothing
is touched.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
from typing import Any

DEFAULT_CONTAINER = "dvwa"
# DVWA serves the SQLi page from the source file for the active security level;
# at "low" that is this file, which holds the vulnerable raw query.
DEFAULT_TARGET = "/var/www/html/vulnerabilities/sqli/source/low.php"


def _run(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def _container_running(container: str) -> bool:
    try:
        r = _run(["docker", "inspect", "-f", "{{.State.Running}}", container])
        return r.returncode == 0 and r.stdout.decode(errors="ignore").strip() == "true"
    except Exception:
        return False


def _read_file(container: str, path: str) -> bytes | None:
    fd, tmp = tempfile.mkstemp()
    os.close(fd)
    try:
        r = _run(["docker", "cp", f"{container}:{path}", tmp])
        if r.returncode != 0:
            return None
        with open(tmp, "rb") as f:
            return f.read()
    except Exception:
        return None
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def _write_file(container: str, path: str, content: bytes) -> bool:
    fd, tmp = tempfile.mkstemp()
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        r = _run(["docker", "cp", tmp, f"{container}:{path}"])
        return r.returncode == 0
    except Exception:
        return False
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass


def verify_patch_live(
    patch: Any,
    payload: str = "' OR '1'='1",
    base: str = "http://localhost:8082",
    container: str = DEFAULT_CONTAINER,
    target_path: str = DEFAULT_TARGET,
) -> dict[str, Any]:
    """Apply ``patch`` to the live DVWA target, re-fire the exploit, restore.

    Returns a dict with:
      - applicable: the patch is a diff that applies to the live file
      - applied:    the patched file was written into the container
      - closed:     True/False if the breach is gone/remains, None if skipped
      - restored:   True/False whether the original file was put back & verified
      - detail:     human-readable summary
      - evidence:   live row counts before/after
    The original file is ALWAYS restored (finally block) and the restore is
    verified by reading the file back.
    """
    from adapt.orchestrator import _apply_unified_diff

    result: dict[str, Any] = {
        "applicable": False,
        "applied": False,
        "closed": None,
        "restored": None,
        "detail": "",
        "evidence": {},
    }

    if not _container_running(container):
        result["detail"] = (
            f"container '{container}' not running or docker unavailable; "
            "live patch verification skipped"
        )
        return result

    original = _read_file(container, target_path)
    if original is None:
        result["detail"] = f"could not read {target_path} from container '{container}'"
        return result

    diff = (getattr(patch, "diff", "") or "").strip()
    patched_text = _apply_unified_diff(original.decode("utf-8", "ignore"), diff)
    if patched_text is None:
        result["detail"] = "patch is not a diff that applies to the live target file"
        return result
    result["applicable"] = True

    try:
        if not _write_file(container, target_path, patched_text.encode("utf-8")):
            result["detail"] = "failed to write patched file into the container"
            return result
        result["applied"] = True

        import requests

        from adapt.sandbox.web_attack import login, set_security, sqli

        session = requests.Session()
        login(session, base)
        set_security(session, base, "low")
        baseline = sqli(session, base, "1")
        attack = sqli(session, base, payload)
        result["evidence"] = {"baseline": baseline, "attack_after_patch": attack}
        # Breach is closed if the injection no longer leaks more than the single
        # legitimate baseline row.
        result["closed"] = attack["rows"] <= max(baseline["rows"], 1)
        result["detail"] = (
            f"after patch: baseline {baseline['rows']} row(s), "
            f"attack {attack['rows']} row(s) -> "
            + ("breach CLOSED by our patch" if result["closed"] else "breach STILL OPEN")
        )
    finally:
        # ALWAYS restore the original file and confirm the restore.
        restored_ok = _write_file(container, target_path, original)
        check = _read_file(container, target_path)
        result["restored"] = bool(restored_ok and check == original)
        if not result["restored"]:
            result["detail"] += (
                " | WARNING: could not confirm restore of the original file; "
                f"restore the container's {target_path} (or restart DVWA) if needed"
            )

    return result
