"""Przelaczenie OpenKneeboard z TinyPedala na panele aplikacji."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import lmu_kneeboard as K  # noqa: E402

PROFILE = "f7174f69-0000-4000-8000-000000000001"
TABS = [{"ID": "{AAAA0000-0000-4000-8000-000000000001}", "Title": "TP Delta", "Type": "WindowCapture",
         "Settings": {"Spec": {"Title": "TinyPedal - Deltabest", "MatchTitle": "Exact"}}},
        {"ID": "{bbbb0000-0000-4000-8000-000000000002}", "Title": "Notes", "Type": "SingleFile"}]
VIEWS = {"AppWindowMode": "Independent", "Views": [
    {"Guid": "{1}", "Name": "Notes", "NonVR": {"Enabled": True}, "DefaultTabID": TABS[1]["ID"],
     "VR": {"Enabled": True, "Type": "Independent"}},
    {"Guid": "{2}", "Name": "TP Delta", "DefaultTabID": TABS[0]["ID"].lower(),
     "VR": {"Enabled": True, "Type": "Independent"}}]}


class Kneeboard(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.folder = self.root / "Profiles" / PROFILE
        self.folder.mkdir(parents=True)
        (self.root / "Profiles.json").write_text(json.dumps({"ActiveProfile": "{%s}" % PROFILE}))
        self.write("Tabs.json", TABS)
        self.write("Views.json", VIEWS)
        p = mock.patch.object(K, "running", return_value=False)
        self.running = p.start()
        self.addCleanup(p.stop)

    def write(self, name, data):
        (self.folder / name).write_text(json.dumps(data), encoding="utf-8")

    def read(self, name):
        return json.loads((self.folder / name).read_text(encoding="utf-8"))

    def test_switch_and_back(self):
        K.switch(self.root, ["dash", "delta"])
        self.assertTrue(K.switched(self.root))
        self.assertEqual([t["Title"] for t in self.read("Tabs.json")], ["TP Delta", "Notes", "LMU VR Dash", "LMU VR Delta"])
        on = {v["Name"]: v["VR"]["Enabled"] for v in self.read("Views.json")["Views"]}
        self.assertEqual(on, {"Notes": True, "TP Delta": False, "LMU VR Dash": True, "LMU VR Delta": True})
        K.restore(self.root)
        self.assertEqual((self.read("Tabs.json"), self.read("Views.json")), (TABS, VIEWS))
        self.assertFalse(K.switched(self.root))

    def test_second_switch_keeps_places_and_the_first_backup(self):
        K.switch(self.root, ["dash"])
        views = self.read("Views.json")
        views["Views"][-1]["VR"]["Config"]["Pose"]["X"] = 0.5       # przesuniete przez uzytkownika
        self.write("Views.json", views)
        K.switch(self.root, ["dash", "car"])
        got = self.read("Views.json")["Views"]
        self.assertEqual([v["Name"] for v in got[2:]], ["LMU VR Dash", "LMU VR Car"])
        self.assertEqual(got[2]["VR"]["Config"]["Pose"]["X"], 0.5)
        K.restore(self.root)
        self.assertEqual(self.read("Views.json"), VIEWS)

    def test_panels_added_by_hand_are_not_doubled(self):
        mine = {"ID": "{CCCC0000-0000-4000-8000-000000000003}", "Title": "Dash", "Type": "WindowCapture",
                "Settings": {"Spec": {"Title": "LMU VR Dash", "MatchTitle": "Exact"}}}
        view = {"Guid": "{3}", "Name": "Dash", "DefaultTabID": mine["ID"], "VR": {"Enabled": True, "Type": "Independent"}}
        tabs, views = K.plan(TABS + [mine], dict(VIEWS, Views=VIEWS["Views"] + [view]), ["dash", "car"])
        self.assertEqual([t["Title"] for t in tabs], ["TP Delta", "Notes", "Dash", "LMU VR Car"])
        self.assertEqual([v["Name"] for v in views["Views"]], ["Notes", "TP Delta", "Dash", "LMU VR Car"])

    def test_nothing_changes_while_it_runs(self):
        self.running.return_value = True
        with self.assertRaises(ValueError):
            K.switch(self.root, ["dash"])
        self.assertEqual(self.read("Tabs.json"), TABS)

    def test_no_openkneeboard(self):
        with self.assertRaises(ValueError):
            K.switch(self.root / "none", ["dash"])


if __name__ == "__main__":
    unittest.main()
