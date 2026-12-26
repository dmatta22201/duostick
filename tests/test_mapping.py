import os
import unittest

from duostick import config
from duostick.mapping import (EV_ABS, EV_KEY, build_layout, map_event, scale_axis)

HERE = os.path.dirname(__file__)
CAPS = {s: {0: (0, 16383), 1: (0, 16383), 5: (0, 1023), 6: (0, 255)} for s in ("left", "right")}


class ScaleTests(unittest.TestCase):
    def test_edges_and_center(self):
        self.assertEqual(scale_axis(0, 0, 16383), -32767)
        self.assertEqual(scale_axis(16383, 0, 16383), 32767)
        self.assertIn(scale_axis(8191, 0, 16383), (-4, -3, -2, 0, 2, 3, 4))

    def test_invert(self):
        self.assertEqual(scale_axis(0, 0, 100, invert=True), 32767)

    def test_deadzone(self):
        self.assertEqual(scale_axis(52, 0, 100, deadzone=0.1), 0)
        self.assertEqual(scale_axis(100, 0, 100, deadzone=0.1), 32767)
        self.assertEqual(scale_axis(0, 0, 100, deadzone=0.1), -32767)

    def test_uncentered_ignores_deadzone(self):
        self.assertEqual(scale_axis(52, 0, 100, deadzone=0.5, centered=False),
                         scale_axis(52, 0, 100))


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.cfg = config.validate(None)
        self.layout = build_layout(self.cfg, CAPS)

    def test_default_counts_unique(self):
        self.assertEqual(len(self.layout.axes), 8)
        self.assertEqual(len(self.layout.hats), 2)
        self.assertEqual(len(self.layout.buttons), 32)
        codes = [c[0] for c in self.layout.abs_codes()]
        self.assertEqual(len(codes), 12)
        self.assertEqual(len(set(codes)), 12)
        self.assertEqual(len(set(self.layout.key_codes())), 32)

    def test_shipped_yaml_equals_defaults(self):
        # Shipped profile + shipped settings.yaml == built-in defaults. Use a temp config dir holding
        # only the shipped settings.yaml so the user's real settings are not read.
        import shutil
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(os.path.join(t, "duostick"))
            shutil.copy(os.path.join(HERE, "..", "config", "settings.yaml"), os.path.join(t, "duostick"))
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": t}):
                self.assertEqual(config.load(os.path.join(HERE, "..", "config", "config.yaml")), self.cfg)

    def test_every_physical_control_mapped_once(self):
        for side in ("left", "right"):
            for code in (0, 1, 5, 6, 16, 17) + tuple(range(0x120, 0x130)):
                etype = EV_KEY if code >= 0x120 else EV_ABS
                self.assertEqual(len(self.layout.route[(side, etype, code)]), 1, (side, code))

    def test_events(self):
        self.assertEqual(map_event(self.layout, "left", EV_ABS, 0, 0), [(EV_ABS, 0x00, -32767)])
        self.assertEqual(map_event(self.layout, "right", EV_ABS, 0, 16383), [(EV_ABS, 0x03, 32767)])
        self.assertEqual(map_event(self.layout, "right", EV_ABS, 6, 255), [(EV_ABS, 0x06, 32767)])
        self.assertEqual(map_event(self.layout, "left", EV_ABS, 16, -1), [(EV_ABS, 0x10, -1)])
        self.assertEqual(map_event(self.layout, "right", EV_ABS, 17, 1), [(EV_ABS, 0x13, 1)])
        self.assertEqual(map_event(self.layout, "left", EV_KEY, 0x120, 1), [(EV_KEY, 0x120, 1)])
        self.assertEqual(map_event(self.layout, "right", EV_KEY, 0x120, 1), [(EV_KEY, 0x2C0, 1)])
        self.assertEqual(map_event(self.layout, "right", EV_KEY, 0x12F, 0), [(EV_KEY, 0x2CF, 0)])
        self.assertEqual(map_event(self.layout, "left", EV_ABS, 99, 5), [])

    def test_swap_sides(self):
        cfg = config.validate({"swap_sides": True})
        m = config.stick_matches(cfg)
        self.assertEqual(m["left"]["phys"], config.DEFAULT_STICKS["right"]["phys"])
        self.assertEqual(m["right"]["phys"], config.DEFAULT_STICKS["left"]["phys"])

    def test_invert_override(self):
        cfg = config.validate({"axes": {"ABS_X": {"source": "left.x", "invert": True}}})
        layout = build_layout(cfg, CAPS)
        self.assertEqual(map_event(layout, "left", EV_ABS, 0, 0), [(EV_ABS, 0, 32767)])
        self.assertEqual(len(layout.axes), 1)


class ValidationTests(unittest.TestCase):
    def assertRejects(self, raw, text):
        with self.assertRaises(config.ConfigError) as cm:
            config.validate(raw)
        self.assertIn(text, str(cm.exception))

    def test_unknown_source(self):
        self.assertRejects({"axes": {"ABS_X": {"source": "left.bogus"}}}, "axes.ABS_X.source")

    def test_button_number_out_of_range(self):
        self.assertRejects({"hats": {"ABS_HAT0": {"source": "left.hat"}}, "axes": {
            "ABS_X": {"source": "left.x"}}, "buttons": {99: "left.btn.1"}}, "buttons.99")

    def test_wrong_kind(self):
        self.assertRejects({"buttons": {1: "left.x"}}, "buttons.1")
        self.assertRejects({"hats": {"ABS_HAT0": {"source": "left.x"}}}, "hats.ABS_HAT0")

    def test_bad_deadzone_and_keys(self):
        self.assertRejects({"axes": {"ABS_X": {"source": "left.x", "deadzone": 1.5}}}, "axes.ABS_X.deadzone")
        self.assertRejects({"bogus": 1}, "config.bogus")
        self.assertRejects({"axes": {"ABS_FOO": {"source": "left.x"}}}, "axes.ABS_FOO")


if __name__ == "__main__":
    unittest.main()


class HatButtonTests(unittest.TestCase):
    def setUp(self):
        raw = {"hats": {"ABS_HAT0": "left.hat"},
               "buttons": {1: "left.btn.1", 33: "right.hat.up", 34: "right.hat.right",
                           35: "right.hat.down", 36: "right.hat.left", 56: "left.hat.up"}}
        self.layout = build_layout(config.validate(raw), CAPS)

    def test_layout(self):
        self.assertEqual(len(self.layout.hats), 1)
        self.assertEqual(self.layout.key_codes(), [0x120, 0x2D0, 0x2D1, 0x2D2, 0x2D3, 0x2E7])
        self.assertEqual([c[0] for c in self.layout.abs_codes() if c[0] >= 0x10], [0x10, 0x11])

    def test_events(self):
        self.assertEqual(map_event(self.layout, "right", EV_ABS, 0x11, -1),
                         [(EV_KEY, 0x2D0, 1), (EV_KEY, 0x2D2, 0)])
        self.assertEqual(map_event(self.layout, "right", EV_ABS, 0x11, 0),
                         [(EV_KEY, 0x2D0, 0), (EV_KEY, 0x2D2, 0)])
        self.assertEqual(map_event(self.layout, "right", EV_ABS, 0x10, 1),
                         [(EV_KEY, 0x2D1, 1), (EV_KEY, 0x2D3, 0)])
        # Left hat feeds both the virtual hat and button 56.
        self.assertEqual(map_event(self.layout, "left", EV_ABS, 0x11, -1),
                         [(EV_ABS, 0x11, -1), (EV_KEY, 0x2E7, 1)])

    def test_rejects_bad_sources(self):
        for raw in ({"buttons": {33: "right.hat.middle"}}, {"buttons": {57: "right.hat.up"}},
                    {"hats": {"ABS_HAT0": "left.hat.up"}}, {"axes": {"ABS_X": "left.hat.up"}}):
            with self.assertRaises(config.ConfigError):
                config.validate(raw)
