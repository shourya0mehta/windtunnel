"""The studio's API: boot, start a strategy, edit and save it, validate, read the file back."""
import json
import threading
import urllib.request
from http.server import ThreadingHTTPServer

import yaml

from windtunnel.studio.server import Studio, make_handler


def _serve(folder):
    st = Studio(folder, None)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(st))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def _get(url):
    return json.loads(urllib.request.urlopen(url, timeout=10).read())


def _post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


def test_studio_round_trip(tmp_path):
    srv, base = _serve(tmp_path)
    try:
        html = urllib.request.urlopen(base + "/", timeout=10).read().decode()
        assert "studio.js" in html and '"mode": "live"' in html
        boot = _get(base + "/api/boot")
        assert {b["kind"] for b in boot["catalog"]} >= {"market.feed", "exit.rules", "reason.analyst"}
        assert boot["recipes"][0]["id"] == "market-check" and "doc" not in boot
        doc = _post(base + "/api/new", {"recipe": "fade-longshots", "name": "my test"})
        assert doc["path"] == "my-test.yaml" and not doc["errors"]
        g = doc["graph"]
        g["markets"] = {"venue": "polymarket", "events": ["some-event"]}
        g["nodes"]["extra"] = {"block": "gate.keyword", "in": {"belief": "market", "markets": "markets"}, "params": {"words": ["rain"]}}
        g["layout"] = {"extra": [400, 300]}
        saved = _post(base + "/api/save", {"path": doc["path"], "graph": g})
        assert saved["errors"] == [] and saved["markets_text"].startswith("Polymarket")
        on_disk = yaml.safe_load((tmp_path / "my-test.yaml").read_text())
        assert on_disk["nodes"]["extra"]["block"] == "gate.keyword" and on_disk["layout"]["extra"] == [400, 300]
        g["nodes"]["broken"] = {"block": "decide.take", "in": {"belief": "markets"}}
        v = _post(base + "/api/validate", {"path": doc["path"], "graph": g})
        assert any("wants a belief wire" in e for e in v["errors"]) and any("needs input 'markets'" in e for e in v["errors"])
        assert _get(base + "/api/graph?path=my-test.yaml")["graph"]["name"] == on_disk["name"]
    finally:
        srv.shutdown()
