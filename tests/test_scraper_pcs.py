import importlib.util
import json
import time
from pathlib import Path

from app import db

ROOT = Path(__file__).resolve().parent.parent


def beat(c, agent_id, name, host=None):
    key = c.get("/api/scraper/key").json()["key"]
    body = {"agent_id": agent_id, "name": name, "state": "running", "workers": 6}
    if host:
        body["host"] = host
    assert c.post("/api/agent/heartbeat", json=body, headers={"X-Agent-Key": key}).status_code == 200


def agents(c):
    return {a["id"]: a for a in c.get("/api/scraper").json()["agents"]}


def test_every_pc_gets_its_own_row_and_running_pcs_come_first(loaded):
    beat(loaded, "pc-b", "Zed", host="DESKTOP-B")
    beat(loaded, "pc-a", "Ace", host="DESKTOP-A")
    db.conn().execute("INSERT INTO agents(id, name, state, last_seen) VALUES('pc-old', 'Aaron', 'running', ?)",
                      (time.time() - 40 * 86400,))
    rows = loaded.get("/api/scraper").json()["agents"]
    assert [a["name"] for a in rows] == ["Ace", "Zed", "Aaron"]                  # running now first, the forgotten PC last
    a = agents(loaded)
    assert a["pc-a"]["online"] and a["pc-a"]["host"] == "DESKTOP-A" and not a["pc-a"]["stale"]
    assert a["pc-old"]["state"] == "offline" and a["pc-old"]["stale"]


def test_two_pcs_sharing_one_id_are_flagged(loaded):
    beat(loaded, "pc-x", "Ace", host="DESKTOP-A")
    beat(loaded, "pc-x", "Ace", host="DESKTOP-A")
    assert not agents(loaded)["pc-x"]["shared"]
    beat(loaded, "pc-x", "Ben", host="DESKTOP-B")                                 # another computer with the copied settings
    assert agents(loaded)["pc-x"]["shared"]


def test_older_scrapers_sharing_an_id_are_flagged_by_their_names(loaded):
    beat(loaded, "pc-y", "Ace")
    beat(loaded, "pc-y", "Ace")
    assert not agents(loaded)["pc-y"]["shared"]
    beat(loaded, "pc-y", "Ben")
    assert agents(loaded)["pc-y"]["shared"]


def _load_scraper(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("scraper_app_under_test", ROOT / "scraper" / "scraper_app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "SETTINGS_FILE", tmp_path / "scraper_settings.json")
    return mod


def test_a_settings_file_copied_from_another_pc_gets_a_new_id(tmp_path, monkeypatch):
    mod = _load_scraper(tmp_path, monkeypatch)
    first = mod.load_settings()
    assert first["agent_id"].startswith("pc-") and mod.load_settings()["agent_id"] == first["agent_id"]   # same PC: kept
    # the same file, copied to another computer
    data = json.loads(mod.SETTINGS_FILE.read_text())
    data.update({"agent_machine": "OTHER-PC|001122334455", "pc_name": "Other PC"})
    mod.SETTINGS_FILE.write_text(json.dumps(data))
    moved = mod.load_settings()
    assert moved["agent_id"] != first["agent_id"]
    assert moved["pc_name"] == mod.socket.gethostname()                                              # not the other PC's name
    assert moved["agent_machine"] == mod.this_machine()


def test_an_old_settings_file_without_a_machine_gets_a_new_id_and_keeps_its_name(tmp_path, monkeypatch):
    mod = _load_scraper(tmp_path, monkeypatch)
    mod.SETTINGS_FILE.write_text(json.dumps({"agent_id": "pc-shared000001", "pc_name": "Ace"}))
    s = mod.load_settings()
    assert s["agent_id"] != "pc-shared000001" and s["pc_name"] == "Ace"
