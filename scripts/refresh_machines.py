"""Nightly refresh of Objects: an incremental walk of each machine, landed here.

Tony's design (2026-10-26): give each re-walk a time and ignore what is older;
periodic full scans validate. For each machine:
  1. its cutoff is the start of its latest completed all-names walk (from the
     landing facts; yanantin.recorder.storage.local.linux.walks); none means a full walk;
  2. it is walked where it lives (scripts/walk_corpus.py over ssh, no credentials there),
     or here for --local;
  3. the walk is landed here with the memory guard (scripts/land_full_corpus.py).
An unreachable machine is skipped and reported. One machine failing does not stop the rest.

    uv run python scripts/refresh_machines.py --hosts ubuntu24 wam-nuc --local [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import NAMESPACE_DNS, uuid5

from yanantin.activity.backends.arango import ArangoDBActivityStreamStore
from yanantin.collector.storage.local.linux.collector import LinuxFilesystemCollector
from yanantin.infra.config import objects_params
from yanantin.recorder.storage.local.linux.walks import latest_walk_start

REPO = Path(__file__).resolve().parents[1]
CORPUS = Path.home() / ".yanantin" / "corpus"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=60"]
REMOTE_UV = "export PATH=$HOME/.local/bin:$PATH; uv run --quiet --python 3.14 --no-project --with yanantin==0.3.1 python -"
# A machine's primary: /etc/machine-id where it exists, otherwise asked of the same
# yanantin the walker runs, so preflight and walk derive it with identical code
# (macOS: darwin:<IOPlatformUUID>:<Data volume UUID>).
# Braces matter: REMOTE_UV starts with "export ...;", and without grouping the
# shell runs uv even after cat succeeded (caught by the 2026-11-09 dry run).
REMOTE_PRIMARY = ("cat /etc/machine-id 2>/dev/null || { " + REMOTE_UV.removesuffix(" -")
                  + " -c 'from yanantin.machine.base import _get_machine_id; print(_get_machine_id())'; }")


def provider_for(machine_id: str):
    return uuid5(NAMESPACE_DNS, f"yanantin.collector.filesystem.{machine_id}")


def cutoff_for(store: ArangoDBActivityStreamStore, provider) -> datetime | None:
    return latest_walk_start(f.data for f in store.query_range(provider))


def land(args_extra: list[str]) -> dict:
    proc = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "land_full_corpus.py"), "--no-reland", *args_extra],
        cwd=REPO, capture_output=True, text=True)
    done = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith('{"phase": "landing"')]
    return {"exit": proc.returncode, "landing": done[0] if done else None,
            "stderr_tail": proc.stderr[-600:] if proc.returncode else ""}


def identity_mismatch(provider, manifest: dict) -> str | None:
    """Why a walk's manifest must not land under provider, or None if it may. The
    cutoff came from provider; a walk reporting another identity is not its walk."""
    walked = manifest.get("provider_id")
    if walked == str(provider):
        return None
    return (f"walk reported provider {walked} (machine-id {manifest.get('machine_id')}), "
            f"but the cutoff was taken for provider {provider}")


def per_host(refresh, host: str) -> dict:
    """Run one host's refresh; a timeout fails that host, not the whole run."""
    try:
        return refresh(host)
    except subprocess.TimeoutExpired as e:
        return {"host": host, "failed": "timeout", "detail": f"{e.cmd} timed out after {e.timeout} s"}


def provider_from_machine_id(machine_id: str):
    """The provider for a valid machine-id, else None: never a provider for an
    empty or placeholder id (Codex finding 9)."""
    from yanantin.machine.evidence import valid_primary

    return provider_for(machine_id) if valid_primary(machine_id) else None


def preflight(host: str) -> tuple[str | None, str]:
    """The provider a host would land under (None if unreadable) and its ssh endpoint."""
    try:
        mid = subprocess.run([*SSH, host, REMOTE_PRIMARY], capture_output=True, text=True, timeout=60)
        found = provider_from_machine_id(mid.stdout.strip()) if mid.returncode == 0 else None
        provider = str(found) if found else None
    except subprocess.TimeoutExpired:
        provider = None
    cfg = subprocess.run(["ssh", "-G", host], capture_output=True, text=True).stdout.split("\n")
    opts = dict(line.split(" ", 1) for line in cfg if " " in line)
    return provider, f"{opts.get('hostname', host)}:{opts.get('port', '22')}"


def plan_walks(hosts: list[tuple[str, str | None, str]]) -> tuple[list[str], list[dict]]:
    """Detector 1 (docs/design-machine-identity-evidence.md): of the aliases that
    yield one provider, walk the first; a later one at the same ssh endpoint is
    the same machine, and one at another endpoint is a collision, refused,
    because keyed landing would overwrite one filesystem's records with the
    other's. Hosts whose provider can't be read pass through to be reported."""
    walk: list[str] = []
    skipped: list[dict] = []
    first: dict[str, tuple[str, str]] = {}
    for alias, provider, endpoint in hosts:
        if provider is None or provider not in first:
            if provider is not None:
                first[provider] = (alias, endpoint)
            walk.append(alias)
            continue
        first_alias, first_endpoint = first[provider]
        if endpoint == first_endpoint:
            skipped.append({"host": alias, "skipped": f"same machine as {first_alias}",
                            "detail": f"same provider {provider} and same ssh endpoint {endpoint}"})
        else:
            skipped.append({"host": alias, "failed": "identity_collision",
                            "detail": f"provider {provider} also came from {first_alias} at {first_endpoint}; "
                                      f"refusing to land {alias} at {endpoint}: keyed landing would "
                                      "overwrite one filesystem's records with the other's"})
    return walk, skipped


def refresh_remote(host: str, store, overlap: float, dry: bool) -> dict:
    mid = subprocess.run([*SSH, host, REMOTE_PRIMARY], capture_output=True, text=True, timeout=60)
    if mid.returncode != 0:
        return {"host": host, "skipped": "no machine-id", "detail": mid.stderr.strip()[-200:]}
    provider = provider_from_machine_id(mid.stdout.strip())
    if provider is None:
        return {"host": host, "skipped": "invalid machine-id", "detail": repr(mid.stdout.strip())[:80]}
    since = cutoff_for(store, provider)
    out = {"host": host, "provider_id": str(provider), "since": since.isoformat() if since else None}
    if dry:
        return {**out, "dry_run": True}
    walk_args = " --root /" + (f" --since {since.isoformat()} --overlap {overlap}" if since else "")
    walker = (REPO / "scripts" / "walk_corpus.py").read_text()
    walk = subprocess.run([*SSH, host, REMOTE_UV + walk_args], input=walker,
                          capture_output=True, text=True, timeout=4 * 3600)
    manifests = [line for line in walk.stdout.splitlines() if line.startswith('{"host"')]
    if walk.returncode != 0 or not manifests:
        return {**out, "failed": "walk", "detail": walk.stderr[-400:]}
    manifest = json.loads(manifests[-1])
    if reason := identity_mismatch(provider, manifest):
        return {**out, "failed": "identity", "detail": reason}
    remote = Path(manifest["jsonl"])
    CORPUS.mkdir(parents=True, exist_ok=True)
    stem = remote.name.removesuffix(".jsonl.gz")
    for suffix in (".jsonl.gz", ".manifest.json"):
        cp = subprocess.run(["scp", "-q", "-o", "BatchMode=yes", f"{host}:{remote.parent}/{stem}{suffix}",
                             str(CORPUS / f"{stem}{suffix}")], capture_output=True, text=True)
        if cp.returncode != 0:
            return {**out, "failed": "copy", "detail": cp.stderr[-300:]}
    # The alias we connected with is the name people use for the machine
    # (gazelle reports itself as pop-os); the landing fact keeps it, and find
    # accepts it.
    mpath = CORPUS / f"{stem}.manifest.json"
    mpath.write_text(json.dumps({**json.loads(mpath.read_text()), "alias": host}, indent=1))
    landed = land(["--from-jsonl", str(CORPUS / f"{stem}.jsonl.gz")])
    if landed["exit"] == 0 or landed["landing"]:
        # The walk is landed and kept here; the machine's copy is no longer needed.
        subprocess.run([*SSH, host, f"rm -f {remote.parent}/{stem}.jsonl.gz"], capture_output=True)
    return {**out, "entries": manifest["entries"], "walk_seconds": manifest["walk_seconds"], **landed}


def refresh_local(store, overlap: float, dry: bool) -> dict:
    provider = LinuxFilesystemCollector(Path("/")).get_provider_id()
    since = cutoff_for(store, provider)
    out = {"host": "local", "provider_id": str(provider), "since": since.isoformat() if since else None}
    if dry:
        return {**out, "dry_run": True}
    extra = ["--all-names"] + (["--since", since.isoformat(), "--overlap", str(overlap)] if since else [])
    return {**out, **land(extra)}


def failed_hosts(results: list[dict]) -> list[dict]:
    """The results that count as a failed night, so the unit fails and the health notice fires.

    - "failed" in a result: the walk, copy or landing failed.
    - a nonzero exit with no landing. A landing that completed is a success even when its
      throughput gate fails (the gate measures speed; land_full_corpus exits 1 for it).
    - "skipped" for any reason except "same machine as ...": an unreachable host ("no
      machine-id", e.g. ssh refused) or an unusable answer ("invalid machine-id") is a
      machine not walked. wam-desktop went four nights unwalked as "skipped" after its
      ssh hardening on 2026-12-03, and nobody was told.
    """
    return [r for r in results
            if "failed" in r
            or (r.get("exit") not in (None, 0) and not r.get("landing"))
            or ("skipped" in r and not re.fullmatch(r"same machine as \S.*", str(r["skipped"])))]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--hosts", nargs="*", default=[], help="ssh aliases of machines to walk")
    ap.add_argument("--local", action="store_true", help="also walk this machine")
    ap.add_argument("--overlap", type=float, default=60.0, help="minutes before the cutoff to include")
    ap.add_argument("--dry-run", action="store_true", help="report each machine's cutoff; walk nothing")
    args = ap.parse_args()

    # Walk facts live with the file index, on its own server (arango-objects).
    store = ArangoDBActivityStreamStore(**objects_params())
    started = datetime.now(timezone.utc).isoformat()
    to_walk, refused = plan_walks([(h, *preflight(h)) for h in args.hosts])
    results = [per_host(lambda h: refresh_remote(h, store, args.overlap, args.dry_run), h)
               for h in to_walk] + refused
    if args.local:
        results.append(refresh_local(store, args.overlap, args.dry_run))
    print(json.dumps({"refresh_started": started, "machines": results}, indent=1, default=str))
    return 1 if failed_hosts(results) else 0


if __name__ == "__main__":
    sys.exit(main())
