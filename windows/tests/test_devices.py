from trickster import devices


class FakeCloud:
    def __init__(self):
        self.reports, self.finished, self.queue, self.added = [], [], [], []

    def report_device(self, *a):
        self.reports.append(a)

    def claim_commands(self, device_id):
        q, self.queue = self.queue, []
        return q

    def finish_command(self, cid, ok, msg):
        self.finished.append((cid, ok, msg))

    def list_devices(self):
        return [{"device_id": "pc2", "name": "Office", "seconds_ago": 5, "open_profiles": []},
                {"device_id": "old", "name": "Gone", "seconds_ago": 999}]

    def add_command(self, *a):
        self.added.append(a)

    def remove_device(self, d):
        pass

    def recent_commands(self):
        return []


class FakeHost:
    def __init__(self):
        self.open_ids = []

    def opened(self):
        return list(self.open_ids)

    def label(self, i):
        return "P" + i

    def find(self, ref):
        return {"14": "a", "Shop": "b"}.get(str(ref))

    def open(self, i):
        self.open_ids.append(i)

    def close(self, i):
        self.open_ids.remove(i)

    def close_all(self):
        n = len(self.open_ids)
        self.open_ids = []
        return n

    def manage(self, args):
        return True, "ok " + args.get("action", "")


def test_agent_runs_commands(tmp_path, monkeypatch):
    monkeypatch.setattr(devices, "IDENTITY", tmp_path / "id.json")
    cloud, host = FakeCloud(), FakeHost()
    agent = devices.Agent(cloud, host, "3.0", lambda: True)
    assert agent.device_id.startswith("t3-")
    cloud.queue = [{"id": "1", "command": "open", "profile_id": "14"},
                   {"id": "2", "command": "open", "profile_id": "nope"},
                   {"id": "3", "command": "close", "profile_id": "14"},
                   {"id": "4", "command": "close_all"},
                   {"id": "5", "command": "manage", "args": {"action": "rename"}}]
    agent.tick()
    assert [(c, ok) for c, ok, _ in cloud.finished] == [("1", True), ("2", False), ("3", True), ("4", True), ("5", True)]
    assert cloud.reports[0][1].endswith("(Trickster 3)")


def test_send_skips_offline(tmp_path, monkeypatch):
    monkeypatch.setattr(devices, "IDENTITY", tmp_path / "id.json")
    cloud = FakeCloud()
    agent = devices.Agent(cloud, FakeHost(), "3.0", lambda: True)
    r = agent.send(["pc2", "old", "x"], "open", "14")
    assert r["sent"] == ["Office"] and r["skipped"] == ["Gone (offline)", "x"]
    assert cloud.added == [("pc2", "open", "14")]
