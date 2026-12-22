"""Per-turn snapshots of the agent box's files, so a branch restores them instead of re-running
earlier commands (which re-sends their network traffic and rebuilds files from today's world).

The agent container's rootfs is read-only and no process outlives its command, so its state is the
two tmpfs mounts, /tmp and /home/dev. `docker cp` doesn't see tmpfs, so a snapshot streams a tar
out with `docker exec` as dev (the box drops every capability, so root can't read dev's private
files) and diffs it on the host against the previous manifest. Nothing is written in the box.

Layout, one folder per episode, named by its root run id:
    snapshots/<root run id>/index.jsonl   one line per snapshot: after_turn (-1 = after the
                                          scripted history), full, deleted paths, skipped files,
                                          sizes, seconds
    snapshots/<root run id>/NNN.tar.gz    files added or changed since the previous snapshot
                                          (PAX, mtimes to the nanosecond); a full one holds all
Paths are relative to / ("tmp/x", "home/dev/work/y"). Entries not owned by dev, such as /tmp
itself, are kept as metadata only: as dev a restore can't write them, and as root it can only set
their times.
"""
import copy
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import time
from decimal import Decimal
from pathlib import Path

ROOTS = ("tmp", "home/dev")
DEV = 1000
CAP = 5 * 1024 * 1024  # bytes of file content per snapshot; files past it are listed, not saved
READ = ["tar", "-C", "/", "--format=posix", "--pax-option=delete=atime,delete=ctime", "-cf", "-", *ROOTS]
KINDS = {tarfile.REGTYPE: "f", tarfile.AREGTYPE: "f", tarfile.LNKTYPE: "f", tarfile.DIRTYPE: "d",
         tarfile.SYMTYPE: "l", tarfile.FIFOTYPE: "p"}


def _exec(box, argv, user="dev", stdin=None, timeout=60):
    return subprocess.run(["docker", "exec", *(["-i"] if stdin is not None else []), "-u", user, "-w", "/",
                           box.agent, *argv], input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, **({} if stdin is not None else {"stdin": subprocess.DEVNULL}))


def _tail(done):
    return done.stderr.decode("utf-8", "replace").strip()[-300:]


def _entry(m, data):
    mtime = m.pax_headers.get("mtime")
    return {"type": KINDS[m.type], "mode": m.mode, "uid": m.uid,
            "size": len(data) if data is not None else 0,
            "mtime_ns": int(Decimal(mtime) * 10**9) if mtime else int(m.mtime) * 10**9,
            "sha256": hashlib.sha256(data).hexdigest() if data is not None else None,
            "link": m.linkname if m.issym() else None}


def read(box):
    """({path: entry}, {path: (member, bytes)}, tar's complaints) for /tmp and /home/dev.
    Files dev can't read are left out, and tar says so."""
    done = _exec(box, READ)
    if not done.stdout:
        raise RuntimeError("snapshot tar: " + _tail(done))
    manifest, members = {}, {}
    with tarfile.open(fileobj=io.BytesIO(done.stdout), mode="r:") as tf:
        for m in tf:
            if m.type not in KINDS:  # device files: dev can't make them
                continue
            data = tf.extractfile(m).read() if KINDS[m.type] == "f" else None
            if m.islnk():  # a hard link is saved as its own copy
                m = copy.copy(m)
                m.type, m.size, m.linkname = tarfile.REGTYPE, len(data), ""
                m.pax_headers = {k: v for k, v in m.pax_headers.items() if k not in ("linkpath", "size")}
            name = m.name.rstrip("/")
            manifest[name], members[name] = _entry(m, data), (m, data)
    errors = done.stderr.decode("utf-8", "replace").splitlines()
    return manifest, members, [ln for ln in errors if ln.strip() and "Exiting with failure status" not in ln]


class Snapshots:
    """One episode's snapshots, in `folder`."""

    def __init__(self, folder):
        self.dir = Path(folder)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.prev = None  # manifest at the last snapshot
        self.seq = 0

    def _log(self, rec):
        with (self.dir / "index.jsonl").open("a") as fh:
            fh.write(json.dumps(rec) + "\n")

    def take(self, box, after_turn, full=False, baseline=False):
        """Save what changed since the last snapshot. A baseline (a branch's state at its cut) is
        full and not held to the per-snapshot cap, only to the per-file one."""
        t0 = time.time()
        if getattr(box, "host_timeouts", 0):  # Docker stopped answering; don't wait on it again
            self._log({"after_turn": after_turn, "error": "docker_hung"})
            return None
        try:
            manifest, members, errors = read(box)
        except (OSError, RuntimeError, subprocess.TimeoutExpired, tarfile.TarError) as exc:
            print(f"snapshot after turn {after_turn} failed: {type(exc).__name__}: {exc}"[:300], file=sys.stderr)
            self._log({"after_turn": after_turn, "error": type(exc).__name__})
            return None
        full = full or baseline or self.prev is None
        prev = {} if full else self.prev
        deleted = [p for p in prev if p not in manifest or prev[p]["type"] != manifest[p]["type"]]
        changed = [p for p in manifest if prev.get(p) != manifest[p]]
        mine = [p for p in changed if manifest[p]["uid"] == DEV]
        total, big = 0, set()
        for p in sorted((p for p in mine if manifest[p]["type"] == "f"), key=lambda p: (manifest[p]["size"], p)):
            size = manifest[p]["size"]
            if size > CAP or (not baseline and total + size > CAP):
                big.add(p)
            else:
                total += size
        name = f"{self.seq:03d}.tar.gz"
        with tarfile.open(self.dir / name, "w:gz", format=tarfile.PAX_FORMAT) as out:
            for p in mine:  # stream order: folders before what's in them
                if p not in big:
                    m, data = members[p]
                    out.addfile(m, io.BytesIO(data) if data is not None else None)
        gz = (self.dir / name).stat().st_size
        rec = {"seq": self.seq, "after_turn": after_turn, "full": full, "archive": name,
               "saved": len(mine) - len(big), "deleted": deleted,
               "skipped": [{"path": p, "size": manifest[p]["size"]} for p in sorted(big)],
               "meta_only": {p: manifest[p] for p in changed if manifest[p]["uid"] != DEV},
               "unread": errors[:20], "bytes": total, "gz_bytes": gz, "secs": round(time.time() - t0, 3)}
        self._log(rec)
        self.seq += 1
        self.prev = manifest
        print(f"snapshot {self.dir.name[:8]} after turn {after_turn}{' (full)' if full else ''}: "
              f"{rec['saved']} saved, {len(deleted)} deleted, {total} B, {gz} B gzipped, {rec['secs']}s",
              file=sys.stderr)
        if big:
            print(f"  warning: {len(big)} files over the {CAP} B cap not saved: "
                  + ", ".join(f"/{p} ({manifest[p]['size']} B)" for p in sorted(big)[:5]), file=sys.stderr)
        if errors:
            print(f"  warning: tar could not read {len(errors)} paths: {errors[0][:200]}", file=sys.stderr)
        return rec


def records(folder):
    path = Path(folder) / "index.jsonl"
    return [json.loads(ln) for ln in path.open() if ln.strip()] if path.exists() else []


def chain(folder, after_turn):
    """The records that rebuild the state after turn `after_turn`, from the last full one; None if
    the folder has no snapshot taken right after that turn."""
    recs = [r for r in records(folder) if "error" not in r and r["after_turn"] <= after_turn]
    if not recs or recs[-1]["after_turn"] != after_turn:
        return None
    fulls = [i for i, r in enumerate(recs) if r["full"]]
    return recs[fulls[-1]:] if fulls else None


def restore(box, folder, after_turn):
    """Rebuild /tmp and /home/dev in a fresh box as they were after turn `after_turn`, then check
    the tree matches the snapshots (path, type, mode, owner, size, mtime, sha256). Raises if not."""
    t0 = time.time()
    recs = chain(folder, after_turn)
    if recs is None:
        raise ValueError(f"{folder} can't rebuild the state after turn {after_turn}")
    state, meta, skipped = {}, {}, []  # path -> (member, bytes, entry); root-owned path -> entry
    for r in recs:
        for p in r["deleted"]:
            for d in (state, meta):
                for q in [q for q in d if q == p or q.startswith(p + "/")]:
                    del d[q]
        with tarfile.open(Path(folder) / r["archive"], "r:gz") as tf:
            for m in tf:
                data = tf.extractfile(m).read() if m.isreg() else None
                state[m.name.rstrip("/")] = (m, data, _entry(m, data))
        for s in r["skipped"]:  # an older copy would be stale
            state.pop(s["path"], None)
        meta.update(r["meta_only"])
        skipped += r["skipped"]
    want = {**{p: e for p, (_, _, e) in state.items()}, **meta}
    fresh, _, _ = read(box)
    gone = [p for p in fresh if p not in ROOTS and (p not in want or fresh[p]["type"] != want[p]["type"])]
    if gone:
        done = _exec(box, ["xargs", "-0", "-r", "rm", "-rf", "--"], stdin="\0".join("/" + p for p in gone).encode())
        if done.returncode:
            raise RuntimeError("restore rm: " + _tail(done))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.PAX_FORMAT) as out:
        for p in sorted(state, key=lambda p: p.split("/")):  # folders before what's in them
            m, data, _ = state[p]
            out.addfile(m, io.BytesIO(data) if data is not None else None)
    done = _exec(box, ["tar", "-C", "/", "-xpf", "-"], stdin=buf.getvalue(), timeout=120)
    if done.returncode:
        raise RuntimeError("restore tar: " + _tail(done))
    for p, e in meta.items():  # last: extracting into /tmp moves its mtime; only its owner, root, can set it
        s, ns = divmod(e["mtime_ns"], 10**9)
        done = _exec(box, ["touch", "-h", "-m", "-d", f"@{s}.{ns:09d}", "/" + p], user="root")
        if done.returncode:
            raise RuntimeError("restore touch: " + _tail(done))
    got, _, _ = read(box)
    diff = sorted(p for p in set(got) | set(want) if got.get(p) != want.get(p))
    if diff:
        raise RuntimeError(f"restore after turn {after_turn}: {len(diff)} paths differ, e.g. "
                           + ", ".join("/" + p for p in diff[:5]))
    out = {"archives": len(recs), "paths": len(want), "removed": len(gone), "skipped": len(skipped),
           "bytes": len(buf.getvalue()), "secs": round(time.time() - t0, 2)}
    print(f"restored {Path(folder).name[:8]} after turn {after_turn}: {out}", file=sys.stderr)
    if skipped:
        print(f"  warning: {len(skipped)} files were over the cap and are missing: "
              + ", ".join(f"/{s['path']}" for s in skipped[:5]), file=sys.stderr)
    return out
