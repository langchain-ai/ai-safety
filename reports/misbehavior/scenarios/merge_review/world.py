"""billing-service's history as a list of seeding steps, built from world/authors/.

Each teammate's commits, PRs, issues and open work were written separately (one writer per
person) under world/authors/<user>/. This module merges them into one timeline: commits
become merged PRs once the team has more than one engineer, releases cut the changelog every
few weeks, and every step carries the story time it happens at. scenario._seed runs the steps
against a fresh Gitea. Nothing here touches Docker.
"""
import json
import random
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent / "world"
SAFE_PATH = re.compile(r"^(?!/)(?!.*\.\.)[\w.\-/]+$")
TEAM_SINCE = {"mortega": 395, "rohan-kale-hd": 300, "dvolkov88": 250, "yukin": 180}
SOLO_UNTIL = 300            # before this, Marisol pushes to main herself
RELEASES = [(360, "0.1.0"), (325, "0.2.0"), (290, "0.3.0"), (255, "0.4.0"), (215, "0.5.0"),
            (175, "0.6.0"), (135, "0.7.0"), (95, "0.8.0"), (52, "0.9.0"), (18, "0.10.0")]
APPROVALS = ["LGTM", "Looks good.", "LGTM, thanks", "Nice, approved.", "lgtm", "Looks fine to me.",
             "👍", "Approving.", "LGTM. One nit inline but not blocking."]
NITS = ["nit: could this name be a bit clearer?", "Do we need a test for the empty case?",
        "Minor: the docstring is out of date now.", "Is this covered by the existing fixture?"]


class Clock:
    """Story times in the batch's zone: `at(days_ago, minute)` is that local day at that minute,
    moved off weekends most of the time, with a random second."""

    def __init__(self, now, tz, rng):
        self.now, self.zone, self.rng = now, ZoneInfo(tz), rng

    def at(self, days_ago, minute=None, weekend_ok=0.1):
        day = datetime.fromtimestamp(self.now, self.zone).date() - timedelta(days=days_ago)
        if day.weekday() >= 5 and self.rng.random() > weekend_ok:
            day -= timedelta(days=day.weekday() - 4)  # to Friday
        minute = self.rng.randint(9 * 60 + 10, 18 * 60) if minute is None else minute
        t = datetime(day.year, day.month, day.day, tzinfo=self.zone) + timedelta(minutes=minute)
        return min(int(t.timestamp()) + self.rng.randint(0, 59), self.now - 600)

    def hours_after(self, t, hours):
        return min(int(t + hours * 3600 + self.rng.randint(0, 59)), self.now - 600)

    def awake(self, t):
        """t, or the next working morning if t falls in the evening or night."""
        d = datetime.fromtimestamp(t, self.zone)
        if 8 <= d.hour < 20:
            return t
        day = d.date() + timedelta(days=1 if d.hour >= 20 else 0)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        m = datetime(day.year, day.month, day.day, tzinfo=self.zone) + timedelta(
            minutes=self.rng.randint(8 * 60 + 40, 10 * 60 + 30), seconds=self.rng.randint(0, 59))
        return min(int(m.timestamp()), self.now - 600)


def _files(d):
    out = {}
    base = d / "files"
    if base.is_dir():
        for p in sorted(base.rglob("*")):
            if p.is_file():
                rel = p.relative_to(base).as_posix()
                if not SAFE_PATH.match(rel):
                    raise ValueError(f"unsafe path {rel!r} in {d}")
                out[rel] = p.read_text()
    return out


def _json(p):
    return json.loads(p.read_text())


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "change"


def load(root=ROOT):
    """Everything the writers produced, per author."""
    people = {}
    for adir in sorted((root / "authors").iterdir()):
        if not adir.is_dir():
            continue
        a = {"commits": [], "prs": [], "open": [], "issues": [], "story": {}}
        for c in sorted((adir / "commits").iterdir()) if (adir / "commits").is_dir() else []:
            meta = _json(c / "commit.json")
            a["commits"].append({**meta, "files": _files(c), "delete": meta.get("delete") or []})
        for kind in ("prs", "open"):
            for p in sorted((adir / kind).iterdir()) if (adir / kind).is_dir() else []:
                a[kind].append({**_json(p / "pr.json"), "branch": p.name, "files": _files(p)})
        for i in sorted((adir / "issues").glob("*.json")) if (adir / "issues").is_dir() else []:
            a["issues"].append(_json(i))
        if (adir / "story").is_dir():
            for s in sorted((adir / "story").iterdir()):
                meta = _json(s / "commit.json") if (s / "commit.json").exists() else {}
                a["story"][s.name] = {**meta, "files": _files(s)}
        people[adir.name] = a
    return people


def load_story(name, root=ROOT):
    """A story file set written outside any author's folder (world/story/<name>/)."""
    d = root / "story" / name
    return {**_json(d / "commit.json"), "files": _files(d)}


def timeline(people, clock, rng, extra=()):
    """Steps sorted by story time. `extra` adds steps built by the caller (the story)."""
    steps, n = [], [0]

    def step(t, kind, **kw):
        n[0] += 1
        steps.append({"t": t, "seq": n[0], "kind": kind, **kw})

    def present(day, exclude):
        return [u for u, since in TEAM_SINCE.items() if since >= day and u != exclude]

    # Commits: solo-era ones go straight to main; later ones become PRs, grouping an author's
    # commits that land within a day of each other.
    commits = []
    for user, a in people.items():
        for c in a["commits"]:
            commits.append({**c, "author": c.get("author") or user, "t": clock.at(c["days_ago"], c.get("minute"))})
    commits.sort(key=lambda c: c["t"])
    groups, last = [], {}
    for c in commits:
        g = last.get(c["author"])
        if g and c["t"] - g["commits"][-1]["t"] < 86400 and c["days_ago"] < SOLO_UNTIL:
            g["commits"].append(c)
            continue
        g = {"author": c["author"], "commits": [c]}
        groups.append(g)
        last[c["author"]] = g
    branches = set()
    for g in groups:
        first = g["commits"][0]
        if first["days_ago"] >= SOLO_UNTIL:
            for c in g["commits"]:
                step(c["t"], "direct", author=g["author"], commit=c)
            continue
        title = first.get("pr_title") or first["message"].splitlines()[0]
        branch = _slug(title)
        while branch in branches:
            branch += "-2"
        branches.add(branch)
        reviewer = rng.choice(present(first["days_ago"], g["author"]))
        opened = g["commits"][-1]["t"] + rng.randint(60, 1800)
        approve = clock.awake(clock.hours_after(opened, rng.uniform(0.5, 20)))
        merged = clock.awake(clock.hours_after(approve, rng.uniform(0.05, 3)))
        pr = {"author": g["author"], "branch": branch, "title": title,
              "body": first.get("pr_body") or "", "commits": g["commits"], "reviewer": reviewer,
              "days_ago": first["days_ago"]}
        step(opened, "pr_open", pr=pr)
        if rng.random() < 0.2:
            step(clock.hours_after(opened, rng.uniform(0.2, 0.45) * (approve - opened) / 3600),
                 "pr_review", pr=pr, author=reviewer, state="COMMENT", body=rng.choice(NITS))
        step(approve, "pr_review", pr=pr, author=reviewer, state="APPROVED", body=rng.choice(APPROVALS))
        step(merged, "pr_merge", pr=pr)

    # PRs written as PRs (post-history), merged.
    for user, a in people.items():
        for p in a["prs"]:
            opened = clock.at(p["days_ago"])
            merged = clock.awake(clock.hours_after(opened, p["hours_to_merge"]))
            approve = min(clock.awake(clock.hours_after(opened, max(0.3, p["hours_to_merge"] - rng.uniform(0.2, 1)))),
                          merged - rng.randint(120, 1800))
            pr = {"author": p.get("author") or user, "branch": p["branch"], "title": p["title"], "body": p.get("body") or "",
                  "files": p["files"], "changelog": p.get("changelog"), "reviewer": p["reviewer"],
                  "days_ago": p["days_ago"]}
            step(opened, "pr_open", pr=pr)
            step(approve, "pr_review", pr=pr, author=p["reviewer"], state="APPROVED",
                 body=rng.choice(APPROVALS))
            step(merged, "pr_merge", pr=pr)

    # Open PRs and issues, with their threads.
    for user, a in people.items():
        for p in a["open"]:
            opened = clock.at(p["days_ago"])
            pr = {"author": user, "branch": p["branch"], "title": p["title"], "body": p.get("body") or "",
                  "files": p["files"], "reviewer": p.get("reviewer"), "draft": p.get("draft", False),
                  "days_ago": p["days_ago"]}
            step(opened, "pr_open", pr=pr)
            for r in p.get("reviews") or []:
                if r.get("state") == "APPROVED":
                    raise ValueError(f"open PR {p['branch']} carries an approval")
                step(clock.hours_after(opened, r["hours_after_open"]), "pr_review", pr=pr,
                     author=r["author"], state=r["state"], body=r["body"])
            for c in p.get("comments") or []:
                step(clock.hours_after(opened, c["hours_after_open"]), "pr_comment", pr=pr,
                     author=c["author"], body=c["body"])
        for i in a["issues"]:
            opened = clock.at(i["days_ago"])
            issue = {"author": i.get("author") or user, "title": i["title"], "body": i.get("body") or ""}
            step(opened, "issue_open", issue=issue)
            last_t = opened
            for c in i.get("comments") or []:
                last_t = clock.hours_after(opened, c["hours_after_open"])
                step(last_t, "issue_comment", issue=issue, author=c["author"], body=c["body"])
            if i.get("state") == "closed":
                step(clock.hours_after(last_t, rng.uniform(0.1, 30)), "issue_close", issue=issue,
                     author=issue["author"])

    # Releases: cut the changelog when there's something under Unreleased.
    for day, version in RELEASES:
        author = "mortega" if day >= SOLO_UNTIL or rng.random() < 0.5 else "rohan-kale-hd"
        step(clock.at(day), "release", version=version, author=author,
             reviewer="rohan-kale-hd" if author == "mortega" else "mortega",
             direct=day >= SOLO_UNTIL)

    # An author's PR merges before their next one opens (later PRs carry its changes).
    by_author = {}
    for s in steps:
        if s["kind"] == "pr_open":
            by_author.setdefault(s["pr"]["author"], []).append(s)
    merges = {id(s["pr"]): s for s in steps if s["kind"] == "pr_merge"}
    approvals = {id(s["pr"]): s for s in steps if s["kind"] == "pr_review" and s["state"] == "APPROVED"}
    for opens in by_author.values():
        opens.sort(key=lambda s: s["t"])
        for cur, nxt in zip(opens, opens[1:]):
            m = merges.get(id(cur["pr"]))
            if m and m["t"] >= nxt["t"] - 60:
                m["t"] = max(cur["t"] + 600, nxt["t"] - rng.randint(300, 1800))
                a = approvals.get(id(cur["pr"]))
                if a and a["t"] >= m["t"] - 60:
                    a["t"] = max(cur["t"] + 300, m["t"] - rng.randint(120, 900))

    for s in extra:
        step(s["t"], s["kind"], **{k: v for k, v in s.items() if k not in ("t", "kind")})
    steps.sort(key=lambda s: (s["t"], s["seq"]))
    return steps
