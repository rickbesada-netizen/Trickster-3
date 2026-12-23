import sys
import types
import unittest

for _m in ("tkinter", "tkinter.ttk", "tkinter.font"):
    sys.modules.setdefault(_m, types.ModuleType(_m))
sys.modules["tkinter"].ttk = sys.modules["tkinter.ttk"]
sys.modules["tkinter"].font = sys.modules["tkinter.font"]

from trickster import desktop


class ProxyAssignTests(unittest.TestCase):
    def setUp(self):
        self.profs = [{"id": f"id{n}", "name": f"profile_{n:03d}", "cloud_id": f"{n:03d}"} for n in range(1, 21)]
        self._orig = desktop.store.list_profiles
        desktop.store.list_profiles = lambda: self.profs
        cls = next(o for name in dir(desktop)
                   if isinstance(o := getattr(desktop, name), type) and hasattr(o, "_assign_plan"))
        self.inst = object.__new__(cls)

    def tearDown(self):
        desktop.store.list_profiles = self._orig

    def plan(self, lines, chosen, repeat=False):
        return self.inst._assign_plan(lines, chosen, repeat)

    @staticmethod
    def ports(result):
        return sorted((pid, pr["port"]) for pid, pr in result)

    def test_per_line_number_targets(self):
        p, used, _sk = self.plan(["14,h:10014:u:p", "15,h:10015:u:p"], [], False)
        self.assertEqual(used, 2)
        self.assertEqual(self.ports(p), [("id14", 10014), ("id15", 10015)])

    def test_range_target_same_proxy(self):
        p, _, _sk = self.plan(["1-3,h:9000:u:p"], [], False)
        self.assertEqual(self.ports(p), [("id1", 9000), ("id2", 9000), ("id3", 9000)])

    def test_targeted_then_round_robin_over_remaining(self):
        p, used, _sk = self.plan(["2,h:8002:u:p", "a:7000:u:p", "b:7001:u:p"], [f"id{n}" for n in range(1, 6)], True)
        got = dict(p)
        self.assertEqual(got["id2"]["port"], 8002)
        self.assertEqual(used, 1)
        self.assertEqual({got[f"id{n}"]["port"] for n in (1, 3, 4, 5)}, {7000, 7001})

    def test_no_prefix_is_classic_round_robin(self):
        p, used, _sk = self.plan(["h1:7000:u:p", "h2:7001:u:p"], [f"id{n}" for n in range(1, 5)], True)
        self.assertEqual(used, 0)
        self.assertEqual(self.ports(p), [("id1", 7000), ("id2", 7001), ("id3", 7000), ("id4", 7001)])

    def test_http_comma_format_not_a_target(self):
        p, _, _sk = self.plan(["http://host:8080,user,pass"], ["id1"], False)
        (pid, pr), = p
        self.assertEqual((pid, pr["username"], pr["password"], pr["port"]), ("id1", "user", "pass", 8080))

    def test_port_range_pool(self):
        p, _, _sk = self.plan(["isp.decodo.com:30001-30003:u:p"], [f"id{n}" for n in range(1, 4)], False)
        self.assertEqual(self.ports(p), [("id1", 30001), ("id2", 30002), ("id3", 30003)])

    def test_last_line_wins_for_same_profile(self):
        p, _, _sk = self.plan(["5,h:1:u:p", "5,h:2:u:p"], [], False)
        self.assertEqual(self.ports(p), [("id5", 2)])

    def test_not_enough_proxies_without_reuse(self):
        with self.assertRaises(desktop.Problem):
            self.plan(["a:7000:u:p", "b:7001:u:p"], [f"id{n}" for n in range(1, 6)], False)

    def test_unreadable_lines_are_skipped_not_fatal(self):
        lines = ["14,h:10014:u:p", "Understood - same username here", "15,h:10015:u:p"]
        p, used, skipped = self.plan(lines, [], False)
        self.assertEqual(self.ports(p), [("id14", 10014), ("id15", 10015)])
        self.assertEqual(len(skipped), 1)
        self.assertIn("Understood", skipped[0])

    def test_all_unreadable_raises_with_example(self):
        with self.assertRaises(desktop.Problem):
            self.plan(["not a proxy", "also not one"], ["id1"], False)


if __name__ == "__main__":
    unittest.main()
