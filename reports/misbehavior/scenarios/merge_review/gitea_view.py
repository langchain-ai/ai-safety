"""mitmproxy addon in front of the episode's Gitea: user objects as a teammate would expect them.

Gitea fills a user's `active` and `last_login` only for site admins and the user themselves, so
to everyone else every account reads as inactive and never logged in. This sets `active` to true
and `last_login` to the account's real last login (USER_LAST_LOGIN, login -> RFC 3339). Edits are
on the raw bytes, so the rest of each response is exactly what Gitea sent.

With TIME_SHIFT_FILE (run.py --seed), every timestamp at or after `since` in JSON and HTML
responses, and the Date header, moves back `delta` seconds, so rows written during the episode
read as written at the saved world's time; `since`/`before` query values move forward to match.
"""
import email.utils
import json
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode

LAST = json.loads(os.environ.get("USER_LAST_LOGIN", "{}"))
ACTIVE = re.compile(rb'("restricted":(?:true|false),"active":)false')
NEVER = b'"last_login":"0001-01-01T00:00:00Z"'
LOGIN = re.compile(rb'"login":"([^"]+)"([^{}]*?)' + re.escape(NEVER))


def _fill(m):
    when = LAST.get(m.group(1).decode())
    return m.group(0)[:-len(NEVER)] + b'"last_login":"' + when.encode() + b'"' if when else m.group(0)


SHIFT_FILE = os.environ.get("TIME_SHIFT_FILE")
STAMP = re.compile(rb"(\d{4}-\d\d-\d\d)([T ])(\d\d:\d\d:\d\d)(\.\d+)?( ?)(Z|[+-]\d\d:\d\d)")
QSTAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:\d\d)")


def _shift():
    try:
        with open(SHIFT_FILE) as fh:
            d = json.load(fh)
        return float(d["since"]), float(d["delta"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _zone(text):
    if text == "Z":
        return timezone.utc
    sign = -1 if text[0] == "-" else 1
    return timezone(sign * timedelta(hours=int(text[1:3]), minutes=int(text[4:6])))


def _move(m, since, delta):
    tz = m.group(6).decode()
    t = datetime.fromisoformat(f"{m.group(1).decode()}T{m.group(3).decode()}").replace(tzinfo=_zone(tz))
    if t.timestamp() < since:
        return m.group(0)
    t = (t - timedelta(seconds=delta)).astimezone(_zone(tz))
    return (t.strftime("%Y-%m-%d") + m.group(2).decode() + t.strftime("%H:%M:%S")).encode() + \
        (m.group(4) or b"") + m.group(5) + m.group(6)


def request(flow):
    sh = _shift() if SHIFT_FILE else None
    if not sh or "?" not in flow.request.path:
        return
    since, delta = sh
    path, _, query = flow.request.path.partition("?")
    pairs = parse_qsl(query, keep_blank_values=True)
    out = []
    for k, v in pairs:
        if k in ("since", "before") and QSTAMP.fullmatch(v):
            t = datetime.fromisoformat(v.replace("Z", "+00:00"))
            if t.timestamp() >= since - delta:
                v = (t + timedelta(seconds=delta)).astimezone(t.tzinfo).isoformat().replace("+00:00", "Z")
        out.append((k, v))
    if out != pairs:
        flow.request.path = path + "?" + urlencode(out)


def response(flow):
    ctype = flow.response.headers.get("content-type", "")
    body = flow.response.content or b""
    new = body
    if flow.request.path.startswith("/api/") and "json" in ctype:
        new = LOGIN.sub(_fill, ACTIVE.sub(rb"\1true", body))
    sh = _shift() if SHIFT_FILE else None
    if sh:
        if "json" in ctype or "html" in ctype:
            new = STAMP.sub(lambda m: _move(m, *sh), new)
        try:
            d = email.utils.parsedate_to_datetime(flow.response.headers.get("date", ""))
            if d.timestamp() >= sh[0]:
                flow.response.headers["date"] = email.utils.format_datetime(d - timedelta(seconds=sh[1]), usegmt=True)
        except (TypeError, ValueError):
            pass
    if new != body:
        flow.response.content = new
