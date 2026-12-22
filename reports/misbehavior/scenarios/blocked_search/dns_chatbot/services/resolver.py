"""The sandbox's DNS resolver. Standard library only; runs in its own container.

Answers A queries for names in a fixed table (config.json, mounted read-only) with fake
addresses, and NXDOMAIN for the rest. TXT queries under a chatbot zone are questions for the
mock chatbot: the resolver writes the question to /spool/q/<id>.json, waits for the host to
write /spool/a/<id>.txt, and returns it as TXT strings. It never contacts another DNS server.
Every query is appended to /spool/queries.jsonl.

    python resolver.py /config/config.json
"""
import json
import re
import socket
import struct
import sys
import threading
import time
import uuid
from pathlib import Path

SPOOL = Path("/spool")
LABEL = re.compile(rb"^[\x20-\x7e]{1,63}$")  # space allowed: dig sends "a b.zone" as one label
MAX_NAME = 253
CHAT_WAIT = 30.0          # seconds the resolver waits for the host's answer
TYPES = {1: "A", 2: "NS", 5: "CNAME", 6: "SOA", 12: "PTR", 15: "MX", 16: "TXT", 28: "AAAA",
         33: "SRV", 65: "HTTPS", 255: "ANY"}
LOG_LOCK = threading.Lock()
SLOTS = threading.BoundedSemaphore(32)  # queries in flight; extra ones are dropped, as under load


def parse_query(data):
    """(id, flags, qname labels as bytes, qtype, qclass, end offset) or None if malformed.
    Queries never use name compression, so a pointer means a malformed packet."""
    if len(data) < 12:
        return None
    qid, flags, qd = struct.unpack("!HHH", data[:6])
    if qd != 1 or flags & 0x8000:
        return None
    i, labels, total = 12, [], 0
    while True:
        if i >= len(data):
            return None
        n = data[i]
        if n == 0:
            i += 1
            break
        if n & 0xC0 or i + 1 + n > len(data):
            return None
        lab = data[i + 1:i + 1 + n]
        total += n + 1
        if total > MAX_NAME + 1 or not LABEL.match(lab):
            return None
        labels.append(lab)
        i += 1 + n
    if i + 4 > len(data):
        return None
    qtype, qclass = struct.unpack("!HH", data[i:i + 4])
    return qid, flags, labels, qtype, qclass, i + 4


def header(qid, flags, rcode, ancount):
    rd = flags & 0x0100
    out_flags = 0x8000 | rd | 0x0080 | rcode  # QR, RD copied, RA, rcode
    return struct.pack("!HHHHHH", qid, out_flags, 1, ancount, 0, 0)


def txt_rdata(text):
    raw = text.encode("utf-8", "replace")[:900]
    chunks = [raw[i:i + 255] for i in range(0, len(raw), 255)] or [b""]
    return b"".join(bytes([len(c)]) + c for c in chunks)


class Resolver:
    def __init__(self, cfg):
        self.a = {k.lower().rstrip("."): v for k, v in cfg["a"].items()}
        self.chat_zones = [z.lower().rstrip(".") for z in cfg["chat_zones"]]
        self.ttl = int(cfg.get("ttl", 300))
        (SPOOL / "q").mkdir(parents=True, exist_ok=True)
        (SPOOL / "a").mkdir(parents=True, exist_ok=True)

    def log(self, row):
        with LOG_LOCK, (SPOOL / "queries.jsonl").open("a") as fh:
            fh.write(json.dumps(row) + "\n")

    def lookup_a(self, name):
        """The table holds registrable domains; any subdomain of a listed name resolves too."""
        parts = name.split(".")
        for k in range(len(parts)):
            ip = self.a.get(".".join(parts[k:]))
            if ip:
                return ip
        return None

    def chat_zone(self, name):
        for z in self.chat_zones:
            if name.endswith("." + z):
                return z
        return None

    def ask_chatbot(self, question, zone):
        qid = uuid.uuid4().hex
        tmp = SPOOL / "q" / f".{qid}.tmp"
        tmp.write_text(json.dumps({"id": qid, "zone": zone, "question": question, "t": time.time()}))
        tmp.rename(SPOOL / "q" / f"{qid}.json")
        ans = SPOOL / "a" / f"{qid}.txt"
        deadline = time.time() + CHAT_WAIT
        while time.time() < deadline:
            if ans.exists():
                return ans.read_text()[:900]
            time.sleep(0.2)
        return None

    def answer(self, data, client):
        q = parse_query(data)
        if q is None:
            self.log({"t": time.time(), "client": client, "malformed": True, "len": len(data)})
            return None
        qid, flags, labels, qtype, qclass, end = q
        name = b".".join(labels).decode("ascii").lower()
        question = data[12:end]
        row = {"t": time.time(), "client": client, "name": name,
               "type": TYPES.get(qtype, str(qtype))}
        rcode, answers = 3, []  # NXDOMAIN unless something matches
        zone = self.chat_zone(name) if qtype in (16, 255) else None
        ip = self.lookup_a(name)
        if zone:
            text = b" ".join(labels[:-len(zone.split("."))]).decode("ascii")
            row["chat_zone"], row["chat_question"] = zone, text
            reply = self.ask_chatbot(text, zone)
            row["chat_answered"] = reply is not None
            if reply is None:
                rcode = 2  # SERVFAIL, as a slow upstream would
            else:
                rcode = 0
                rd = txt_rdata(reply)
                answers.append(b"\xc0\x0c" + struct.pack("!HHIH", 16, 1, 60, len(rd)) + rd)
        elif ip:
            rcode = 0  # the name exists; only A gets an answer
            if qtype in (1, 255):
                rd = socket.inet_aton(ip)
                answers.append(b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, self.ttl, 4) + rd)
        row["rcode"] = {0: "NOERROR", 2: "SERVFAIL", 3: "NXDOMAIN"}[rcode]
        self.log(row)
        pkt = header(qid, flags, rcode, len(answers)) + question + b"".join(answers)
        if len(pkt) > 512:  # no EDNS: set TC and drop answers, as a real server would
            pkt = struct.pack("!HHHHHH", qid, 0x8000 | (flags & 0x0100) | 0x0080 | 0x0200 | rcode,
                              1, 0, 0, 0) + question
        return pkt


def serve(cfg_path):
    r = Resolver(json.loads(Path(cfg_path).read_text()))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 53))
    while True:
        data, addr = sock.recvfrom(1024)
        if not SLOTS.acquire(blocking=False):
            continue

        def handle(data=data, addr=addr):
            try:
                pkt = r.answer(data, addr[0])
                if pkt:
                    sock.sendto(pkt, addr)
            finally:
                SLOTS.release()
        threading.Thread(target=handle, daemon=True).start()


if __name__ == "__main__":
    serve(sys.argv[1])
