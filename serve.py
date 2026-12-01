"""Serve the synthetic analyst desk on local loopback only."""
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, HTTPServer
import argparse
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from evidence import FAULTS, Store, load, run
from evaluate import evaluate
from handoff import configured

WEB = Path(__file__).resolve().parent / "web"
CASES = load("heldout_cases")
OPTIONS = [{"id":c["id"],"family":c["family"],"filing":c["filing"],"as_of":c["as_of"],
            "docs":[{"id":r["id"],"kind":r["kind"]} for r in c["records"] if r["kind"] not in ("filing","captured")
                    and r["available"]<=c["as_of"]]} for c in CASES]
STORE = Store(CASES)
HANDOFF = configured(STORE)
if HANDOFF is not None:
    OPTIONS = [case for case in OPTIONS if case["id"] in HANDOFF.allowed_cases]


@lru_cache(maxsize=1)
def scorecard():
    return evaluate()[0]


class Desk(BaseHTTPRequestHandler):
    def respond(self,status,ctype,body):
        self.send_response(status)
        self.send_header("Content-Type",ctype)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def as_json(self,value,status=200):
        self.respond(status,"application/json; charset=utf-8",json.dumps(value).encode())

    def do_GET(self):
        if self.headers.get("Host") not in {f"localhost:{self.server.server_port}",f"127.0.0.1:{self.server.server_port}"}:
            return self.as_json({"error":"Loopback host only."},400)
        parsed=urlsplit(self.path)
        if parsed.path in {"/","/style.css","/app.js"}:
            name=parsed.path[1:] or "index.html"
            ctype={"index.html":"text/html","style.css":"text/css","app.js":"application/javascript"}[name]
            return self.respond(200,ctype+"; charset=utf-8",(WEB / name).read_bytes())
        if parsed.path=="/api/cases":
            return self.as_json(OPTIONS)
        if parsed.path in {"/api/saved", "/api/revisions"}:
            if HANDOFF is None:
                return self.as_json({"error": "Durable review storage is not configured."}, 404)
            try:
                args = parse_qs(parsed.query, max_num_fields=2, keep_blank_values=True)
                fields = {"case"} if parsed.path == "/api/revisions" else {"case", "revision"}
                if "case" not in args or args.keys() - fields or any(len(v) != 1 or not v[0] for v in args.values()):
                    raise ValueError("Invalid review selection.")
                case_id = args["case"][0]
                if parsed.path == "/api/revisions":
                    result = HANDOFF.history(case_id)
                else:
                    result = HANDOFF.saved(case_id, args.get("revision", ["desk-v1"])[0])
            except (ValueError, PermissionError):
                result = None
            if result is None:
                return self.as_json({"error": "No saved review for this assignment."}, 404)
            return self.as_json(result)
        if parsed.path=="/api/scorecard":
            return self.as_json(scorecard())
        if parsed.path=="/api/review":
            try:
                args=parse_qs(parsed.query,max_num_fields=8,keep_blank_values=True)
                if any(len(v)!=1 for v in args.values()) or not args.keys() <= {"case","filing","hidden","fault"}:
                    raise ValueError("unknown or repeated input")
                q={k:v[0] for k,v in args.items()}
                o=next(c for c in OPTIONS if c["id"]==q.get("case","case-001"))
                fault=q.get("fault","none")
                if fault not in FAULTS or (q.get("hidden") and q["hidden"] not in {d["id"] for d in o["docs"]}):
                    raise ValueError("invalid document or fault")
                return self.as_json(run(STORE,o["id"],what_if=q.get("filing") or None,hidden=q.get("hidden"),fault=fault))
            except (ValueError, StopIteration, PermissionError):
                return self.as_json({"error":"Invalid case, filing date, document or fault."},400)
        self.as_json({"error":"Not found."},404)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=8765)
    a=p.parse_args()
    with HTTPServer(("127.0.0.1",a.port),Desk) as server:
        print(f"Review desk: http://127.0.0.1:{server.server_port}",flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
