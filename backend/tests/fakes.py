"""
Test doubles for EXTERNAL services only.

The application code under test is the real code: real FastAPI routes,
real SQLite, real WebsiteScraper (over HTTP to a local site), real
scoring/proposal engine, real pandas/openpyxl export and real smtplib
(talking to a local SMTP sink). Only these externals are replaced:

* Foursquare Places API  -> fixture JSON (requests.get patched for that host)
* Prospect websites      -> local HTTP server
* Gemini                 -> FakeGemini with deterministic JSON
* SMTP provider          -> SMTPSink (local, records messages)
"""

import base64
import json
import socket
import socketserver
import sys
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def ensure_genai_importable():
    """If google-genai isn't installed, register a stub so imports work."""
    try:
        import google.genai  # noqa: F401
    except Exception:
        g = sys.modules.get("google") or types.ModuleType("google")
        genai = types.ModuleType("google.genai")

        class Client:  # pragma: no cover
            def __init__(self, *a, **k):
                raise RuntimeError("google-genai not installed")

        genai.Client = Client
        g.genai = genai
        sys.modules["google"] = g
        sys.modules["google.genai"] = genai


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


# ------------------------------------------------------------------
# Local prospect websites
# ------------------------------------------------------------------

SITES = {
    # Deck builder with a valid email on /contact -> should QUALIFY
    "/acme": {
        "/": "<html><body><h1>Acme Deck Design</h1><h2>Deck design and deck builder services</h2></body></html>",
        "/contact": '<html><body><p>Email us: <a href="mailto:hello@acmedecks.test">hello@acmedecks.test</a> or call (912) 555-0100</p></body></html>',
        "/services": "<html><body><h2>Composite deck</h2><h3>Deck railing</h3></body></html>",
    },
    # Second deck builder -> should QUALIFY
    "/bayside": {
        "/": "<html><body><h1>Bayside Deck Design Co</h1><h2>Outdoor deck design</h2><p>info@baysidedeck.test</p></body></html>",
    },
    # No email anywhere -> cannot qualify
    "/noemail": {
        "/": "<html><body><h1>Quiet Builders</h1><p>Deck design by appointment</p></body></html>",
    },
}


def _handler_for(pages):
    class _SiteHandler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.split("?")[0].rstrip("/") or "/"
            if path in pages:
                body = pages[path].encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    return _SiteHandler


def start_sites():
    """One local web server per prospect site (the scraper looks for
    /about, /contact, /team, /services at the site root)."""
    bases = {}
    servers = []
    for name, pages in SITES.items():
        port = free_port()
        srv = ThreadingHTTPServer(("127.0.0.1", port), _handler_for(pages))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        bases[name.strip("/")] = f"http://127.0.0.1:{port}"
    return servers, bases


# ------------------------------------------------------------------
# Foursquare fixture
# ------------------------------------------------------------------

def foursquare_places(sites):
    return [
        {
            "fsq_place_id": "1",
            "name": "Acme Deck Design",
            "categories": [{"name": "Deck Builder"}],
            "location": {"formatted_address": "1 Bay St, Savannah, GA 31401", "locality": "Savannah", "region": "Georgia", "country": "US", "postcode": "31401"},
            "tel": "(912) 555-0100",
            "website": sites["acme"],
        },
        {
            "fsq_place_id": "2",
            "name": "Bayside Deck Design Co",
            "categories": [{"name": "Deck Builder"}],
            "location": {"address": "2 River St", "locality": "Savannah", "region": "Georgia", "country": "US", "postcode": "31401"},
            "website": sites["bayside"],
        },
        {
            "fsq_place_id": "3",
            "name": "Quiet Builders",
            "categories": [{"name": "Contractor"}],
            "location": {"locality": "Pooler", "region": "Georgia", "country": "US"},
            "website": sites["noemail"],
        },
        # Duplicate website -> removed by leads.cleaner.deduplicate
        {
            "fsq_place_id": "4",
            "name": "Acme Deck Design (dup)",
            "categories": [{"name": "Deck Builder"}],
            "location": {"locality": "Savannah", "region": "Georgia"},
            "website": sites["acme"],
        },
    ]


class FakeResponse:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self._payload


def patch_foursquare(sites, calls=None):
    """Patch requests.get only for the Foursquare host."""
    import providers.foursquare_provider as fp

    real_get = fp.requests.get

    def fake_get(url, headers=None, params=None, timeout=None, **kw):
        if "places-api.foursquare.com" in url:
            if calls is not None:
                calls.append({"url": url, "headers": headers, "params": params})
            if (params or {}).get("query") == "__fail__":
                return FakeResponse(401, {"message": "Invalid API key"})
            limit = int((params or {}).get("limit", 50))
            return FakeResponse(200, {"results": foursquare_places(sites)[:limit]})
        return real_get(url, headers=headers, params=params, timeout=timeout, **kw)

    fp.requests = types.SimpleNamespace(get=fake_get, RequestException=fp.requests.RequestException)


# ------------------------------------------------------------------
# Gemini
# ------------------------------------------------------------------

class FakeGemini:
    calls = []

    def __init__(self):
        pass

    def generate(self, prompt):
        FakeGemini.calls.append(prompt)
        if prompt.startswith("Return JSON only"):
            return json.dumps({
                "relevant": True,
                "services": ["Deck Design"],
                "personalization": "Builds composite decks in Savannah.",
                "possible_pain_point": "Permit drawings",
                "reason": "Deck builder matching target service.",
            })
        # email generation
        return "```json\n" + json.dumps({
            "subject": "Deck permit drawings support",
            "body": "Hi team,\n\nWe help deck builders with permit-ready drawings.\n\nWould a quick call make sense?\n\nBest regards,\nSomeone Else",
        }) + "\n```"


def patch_gemini():
    import outreach
    import pipeline
    pipeline.GeminiClient = FakeGemini
    outreach.GeminiClient = FakeGemini


# ------------------------------------------------------------------
# SMTP sink (no TLS) — records every message it receives
# ------------------------------------------------------------------

class SMTPSink:
    def __init__(self):
        self.messages = []
        self.logins = []
        self.connections = 0
        sink = self

        class Handler(socketserver.StreamRequestHandler):
            def w(self, line):
                self.wfile.write((line + "\r\n").encode())

            def handle(self):
                sink.connections += 1
                self.w("220 sink ESMTP")
                mail_from, rcpts, data_mode, buf = None, [], False, []
                while True:
                    raw = self.rfile.readline()
                    if not raw:
                        return
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if data_mode:
                        if line == ".":
                            sink.messages.append({"from": mail_from, "to": rcpts, "data": "\n".join(buf)})
                            data_mode, buf, rcpts = False, [], []
                            self.w("250 OK queued")
                        else:
                            buf.append(line[1:] if line.startswith("..") else line)
                        continue
                    cmd = line.split(" ")[0].upper()
                    if cmd in ("EHLO", "HELO"):
                        self.wfile.write(b"250-sink\r\n250-AUTH PLAIN LOGIN\r\n250 8BITMIME\r\n")
                    elif cmd == "AUTH":
                        parts = line.split(" ")
                        if parts[1].upper() == "PLAIN":
                            cred = parts[2] if len(parts) > 2 else ""
                            if not cred:
                                self.w("334 ")
                                cred = self.rfile.readline().decode().strip()
                            sink.logins.append(base64.b64decode(cred).split(b"\x00")[1].decode())
                            self.w("235 Authentication successful")
                        else:
                            self.w("334 VXNlcm5hbWU6")
                            user = base64.b64decode(self.rfile.readline().strip()).decode()
                            self.w("334 UGFzc3dvcmQ6")
                            self.rfile.readline()
                            sink.logins.append(user)
                            self.w("235 Authentication successful")
                    elif cmd == "MAIL":
                        mail_from = line[10:].strip("<> ")
                        self.w("250 OK")
                    elif cmd == "RCPT":
                        rcpts.append(line[8:].strip("<> "))
                        self.w("250 OK")
                    elif cmd == "DATA":
                        data_mode = True
                        self.w("354 End data with <CR><LF>.<CR><LF>")
                    elif cmd in ("RSET", "NOOP"):
                        self.w("250 OK")
                    elif cmd == "QUIT":
                        self.w("221 Bye")
                        return
                    else:
                        self.w("502 Not implemented")

        self.port = free_port()
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", self.port), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
