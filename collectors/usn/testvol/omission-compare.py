"""Part B of the omission measurement. Run UNELEVATED, right after omission-probe.ps1.

Reads the newest complete C: run (written by the privileged collector in part A), then reads the same USN range
with FSCTL_READ_UNPRIVILEGED_USN_JOURNAL through a root-directory handle, and compares record by record (USN, file
reference, reason). Prints counts and the USNs present in one read but not the other, plus what happened to the
two probe files. Prints no file names except the probe files'. Read-only.

Usage: python -I omission-compare.py [run_root]   (default C:\\yanantin-runs\\usn)
"""
import ctypes
import gzip
import json
import os
import struct
import sys
from ctypes import wintypes as w

FSCTL_QUERY_USN_JOURNAL = 0x000900F4
FSCTL_READ_UNPRIVILEGED_USN_JOURNAL = 0x000903AB  # CTL_CODE(FILE_DEVICE_FILE_SYSTEM, 234, METHOD_NEITHER, FILE_ANY_ACCESS)
PROBES = ("admin-only.txt", "everyone.txt")


def newest_complete_run(root):
    """The complete run with the latest run_id, across all volumes (part A's run is the newest)."""
    runs = []
    for vol in os.listdir(root):
        for run_id in os.listdir(os.path.join(root, vol)):
            m = os.path.join(root, vol, run_id, "manifest.json")
            if os.path.isfile(m):
                with open(m, encoding="utf-8") as f:
                    man = json.load(f)
                if man.get("outcome") == "complete" and man.get("start_usn") is not None:
                    runs.append((run_id, os.path.join(root, vol, run_id), man))
    if not runs:
        return None
    _, d, man = max(runs)
    return d, man


def privileged_records(run_dir, man):
    path = os.path.join(run_dir, man["records"]["path"])
    opener = gzip.open if path.endswith(".gz") else open
    out, probes = {}, {}
    with opener(path, "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if r["kind"] != "usn_record" or r.get("undecoded"):
                continue
            ref = int(r["file_reference_number"], 16) & 0xFFFFFFFFFFFFFFFF
            out[int(r["usn"])] = (ref, r["reason"])
            if r.get("file_name") in PROBES:
                probes.setdefault(r["file_name"], set()).add(ref)
    return out, probes


def unprivileged_records(lo, hi):
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = w.HANDLE
    h = k.CreateFileW("C:\\", 0x80, 3, None, 3, 0x02000000, None)
    if h in (None, w.HANDLE(-1).value):
        sys.exit(f"open C:\\ failed: {ctypes.get_last_error()}")
    q = ctypes.create_string_buffer(80)
    n = w.DWORD()
    if not k.DeviceIoControl(h, FSCTL_QUERY_USN_JOURNAL, None, 0, q, 80, ctypes.byref(n), None):
        sys.exit(f"query failed: {ctypes.get_last_error()}")
    jid, first = struct.unpack_from("<Qq", q.raw)
    start = max(lo, first)
    out, cur = {}, start
    buf = ctypes.create_string_buffer(1 << 20)
    while cur < hi:
        inp = struct.pack("<qIIQQQHH", cur, 0xFFFFFFFF, 0, 0, 0, jid, 2, 4)
        if not k.DeviceIoControl(h, FSCTL_READ_UNPRIVILEGED_USN_JOURNAL, inp, len(inp), buf, 1 << 20, ctypes.byref(n), None):
            sys.exit(f"unprivileged read at {cur} failed: {ctypes.get_last_error()}")
        nxt = struct.unpack_from("<q", buf.raw, 0)[0]
        off = 8
        while off + 60 <= n.value:
            ln = struct.unpack_from("<I", buf.raw, off)[0]
            if ln == 0:
                break
            ref, _parent, usn, _ts, reason = struct.unpack_from("<QQqqI", buf.raw, off + 8)
            if usn < hi:
                out[usn] = (ref, reason)
            off += ln
        if nxt <= cur:
            break
        cur = nxt
    return out, start, jid


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else r"C:\yanantin-runs\usn"
    found = newest_complete_run(root)
    if not found:
        sys.exit("no complete run found")
    run_dir, man = found
    priv, probes = privileged_records(run_dir, man)
    lo, hi = int(man["start_usn"]), int(man["next_usn"])
    unpriv, start, jid = unprivileged_records(lo, hi)
    if str(jid) != man["journal_id"]:
        sys.exit(f"journal changed since part A ({man['journal_id']} -> {jid}); run part A again")
    priv_in = {u: v for u, v in priv.items() if u >= start}
    only_priv = sorted(set(priv_in) - set(unpriv))
    only_unpriv = sorted(set(unpriv) - set(priv_in))
    differ = sorted(u for u in set(priv_in) & set(unpriv) if priv_in[u] != unpriv[u])
    print(f"run {os.path.basename(run_dir)}, USN range compared [{start}, {hi})"
          f"{' (the first part was purged before part B)' if start > lo else ''}")
    print(f"privileged records: {len(priv_in)}   unprivileged records: {len(unpriv)}")
    print(f"only in privileged: {len(only_priv)}   only in unprivileged: {len(only_unpriv)}   "
          f"same USN, different reference or reason: {len(differ)}")
    if only_priv:
        print("first USNs only in privileged:", only_priv[:20])
    for name in PROBES:
        refs = probes.get(name, set())
        p = sorted(u for u, (r, _) in priv_in.items() if r in refs)
        q = sorted(u for u, (r, _) in unpriv.items() if r in refs)
        print(f"{name}: privileged {len(p)} records, unprivileged {len(q)} records")


if __name__ == "__main__":
    main()
