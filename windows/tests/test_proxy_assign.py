import sys, types
for _m in ("tkinter", "tkinter.ttk", "tkinter.font"):
    sys.modules.setdefault(_m, types.ModuleType(_m))
sys.modules["tkinter"].ttk = sys.modules["tkinter.ttk"]
sys.modules["tkinter"].font = sys.modules["tkinter.font"]

import pytest
from trickster import desktop


@pytest.fixture
def plan(monkeypatch):
    profs = [{"id": f"id{n}", "name": f"profile_{n:03d}", "cloud_id": f"{n:03d}"} for n in range(1, 21)]
    monkeypatch.setattr(desktop.store, "list_profiles", lambda: profs)
    cls = next(o for name in dir(desktop) if isinstance(o := getattr(desktop, name), type) and hasattr(o, "_assign_plan"))
    inst = object.__new__(cls)
    return lambda lines, chosen, repeat=False: inst._assign_plan(lines, chosen, repeat)


def ports(result):
    return sorted((pid, pr["port"]) for pid, pr in result)


def test_per_line_number_targets(plan):
    p, used = plan(["14,h:10014:u:p", "15,h:10015:u:p"], [], False)
    assert used == 2 and ports(p) == [("id14", 10014), ("id15", 10015)]


def test_range_target_same_proxy(plan):
    p, _ = plan(["1-3,h:9000:u:p"], [], False)
    assert ports(p) == [("id1", 9000), ("id2", 9000), ("id3", 9000)]


def test_targeted_then_round_robin_over_remaining(plan):
    p, used = plan(["2,h:8002:u:p", "a:7000:u:p", "b:7001:u:p"], [f"id{n}" for n in range(1, 6)], True)
    got = dict(p)
    assert got["id2"]["port"] == 8002 and used == 1
    assert {got[f"id{n}"]["port"] for n in (1, 3, 4, 5)} == {7000, 7001}


def test_no_prefix_is_classic_round_robin(plan):
    p, used = plan(["h1:7000:u:p", "h2:7001:u:p"], [f"id{n}" for n in range(1, 5)], True)
    assert used == 0 and ports(p) == [("id1", 7000), ("id2", 7001), ("id3", 7000), ("id4", 7001)]


def test_http_comma_format_not_mistaken_for_target(plan):
    p, _ = plan(["http://host:8080,user,pass"], ["id1"], False)
    (pid, pr), = p
    assert pid == "id1" and pr["username"] == "user" and pr["password"] == "pass" and pr["port"] == 8080


def test_port_range_pool(plan):
    p, _ = plan(["isp.decodo.com:30001-30003:u:p"], [f"id{n}" for n in range(1, 4)], False)
    assert ports(p) == [("id1", 30001), ("id2", 30002), ("id3", 30003)]


def test_last_line_wins_for_same_profile(plan):
    p, _ = plan(["5,h:1:u:p", "5,h:2:u:p"], [], False)
    assert ports(p) == [("id5", 2)]


def test_not_enough_proxies_without_reuse(plan):
    with pytest.raises(desktop.Problem):
        plan(["a:7000:u:p", "b:7001:u:p"], [f"id{n}" for n in range(1, 6)], False)
