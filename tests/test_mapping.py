import os
import unittest

import yaml

from duostick import config
from duostick.mapping import (EV_ABS, EV_KEY, build_layout, describe_layout, hat_button_events, map_event,
                              scale_axis)

HERE = os.path.dirname(__file__)
ROOT = os.path.join(HERE, "..")
CAPS = {s: {0: (0, 16383), 1: (0, 16383), 5: (0, 255), 6: (0, 255)} for s in ("left", "right")}
DEVICE = config.validate_device(yaml.safe_load(open(os.path.join(ROOT, "config", "settings.yaml"))))


def cfg_from(profile, device=DEVICE):
    return config.validate(device, config.validate_profile(profile))


def shipped(name):
    return yaml.safe_load(open(os.path.join(ROOT, "config", name)))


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


class ShippedProfileTests(unittest.TestCase):
    """The shipped config.yaml: game axis numbers as written in the file."""
    def setUp(self):
        self.cfg = cfg_from(shipped("config.yaml"))
        self.layout = build_layout(self.cfg, CAPS)

    def test_counts(self):
        self.assertEqual((len(self.layout.axes), len(self.layout.hats), len(self.layout.buttons)), (8, 2, 32))
        self.assertEqual(self.layout.filler_axes(), [])
        self.assertEqual(len(self.layout.key_codes()), 32)

    def test_every_physical_control_mapped_once(self):
        for side in ("left", "right"):
            for code in (0, 1, 5, 6, 16, 17) + tuple(range(0x120, 0x130)):
                etype = EV_KEY if code >= 0x120 else EV_ABS
                self.assertEqual(len(self.layout.route[(side, etype, code)]), 1, (side, code))

    def test_axis_numbers_follow_the_file(self):
        prof = shipped("config.yaml")["axes"]
        for control, target in prof.items():
            n = int((target if isinstance(target, str) else target["to"])[4:])
            side, ctrl = control.split(".")
            src = {"x": 0, "y": 1, "twist": 5, "slider": 6}[ctrl]
            ev = map_event(self.layout, side, EV_ABS, src, 0)
            self.assertEqual(ev[0][1], n - 1, control)   # game axis N == evdev code N-1

    def test_no_deadzones_or_inversion(self):
        for a in self.layout.axes:
            self.assertEqual((a.invert, a.deadzone), (False, 0.0), a.source)

    def test_button_events(self):
        self.assertEqual(map_event(self.layout, "left", EV_KEY, 0x120, 1), [(EV_KEY, 0x120, 1)])
        self.assertEqual(map_event(self.layout, "right", EV_KEY, 0x120, 1), [(EV_KEY, 0x2C0, 1)])
        self.assertEqual(map_event(self.layout, "left", EV_ABS, 99, 5), [])


class FormatTests(unittest.TestCase):
    def test_axis_options(self):
        cfg = cfg_from({"axes": {"left.x": {"to": "axis1", "invert": True}}, "hats": {}, "buttons": {}})
        layout = build_layout(cfg, CAPS)
        self.assertEqual(map_event(layout, "left", EV_ABS, 0, 0), [(EV_ABS, 0, 32767)])

    def test_any_control_to_any_axis(self):
        cfg = cfg_from({"axes": {"left.y": "axis6", "left.slider": "axis2"}, "hats": {}, "buttons": {}})
        layout = build_layout(cfg, CAPS)
        self.assertEqual(map_event(layout, "left", EV_ABS, 1, 0)[0][1], 5)
        self.assertEqual(map_event(layout, "left", EV_ABS, 6, 0)[0][1], 1)

    def test_gaps_are_filled_so_numbers_do_not_shift(self):
        cfg = cfg_from({"axes": {"left.x": "axis1", "left.y": "axis4"},
                        "hats": {"right.hat": "hat2"}, "buttons": {"left.btn.1": "button3"}})
        layout = build_layout(cfg, CAPS)
        self.assertEqual(layout.filler_axes(), [1, 2])
        self.assertEqual([c[0] for c in layout.abs_codes()], [0, 1, 2, 3, 0x10, 0x11, 0x12, 0x13])
        self.assertEqual(layout.key_codes(), [0x120, 0x121, 0x122])
        text = describe_layout(layout)
        self.assertIn("axis2", text)
        self.assertIn("unused", text)
        self.assertIn("axis4  <- left.y", text)

    def test_swap_sides(self):
        dev = dict(DEVICE, swap_sides=True)
        m = config.stick_matches(cfg_from(shipped("config.yaml"), dev))
        self.assertEqual(m["left"], DEVICE["sticks"]["right"])
        self.assertEqual(m["right"], DEVICE["sticks"]["left"])

    def test_null_button_is_unmapped(self):
        cfg = cfg_from({"axes": {"left.x": "axis1"}, "hats": {}, "buttons": {"left.btn.1": None}})
        self.assertEqual(cfg["buttons"], {})


class ValidationTests(unittest.TestCase):
    def assertRejects(self, raw, text):
        with self.assertRaises(config.ConfigError) as cm:
            config.validate_profile(raw)
        self.assertIn(text, str(cm.exception))

    def prof(self, **kw):
        p = {"axes": {"left.x": "axis1"}, "hats": {}, "buttons": {}}
        p.update(kw)
        return p

    def test_old_format_is_explained(self):
        self.assertRejects(self.prof(axes={"ABS_X": {"source": "left.x"}}), "old format")
        self.assertRejects(self.prof(buttons={1: "left.btn.1"}), "old format")

    def test_unknown_control(self):
        self.assertRejects(self.prof(axes={"left.bogus": "axis1"}), "axes.left.bogus")

    def test_wrong_kind(self):
        self.assertRejects(self.prof(axes={"left.hat": "axis1"}), "cannot go in axes")
        self.assertRejects(self.prof(hats={"left.x": "hat1"}), "cannot go in hats")
        self.assertRejects(self.prof(buttons={"left.x": "button1"}), "cannot go in buttons")
        self.assertRejects(self.prof(axes={"left.x": "button1"}), "expected axis1")

    def test_target_out_of_range(self):
        self.assertRejects(self.prof(axes={"left.x": "axis12"}), "1..11")
        self.assertRejects(self.prof(hats={"left.hat": "hat5"}), "1..4")
        self.assertRejects(self.prof(buttons={"left.btn.1": "button57"}), "1..56")
        self.assertRejects(self.prof(axes={"left.x": "axis0"}), "1..11")

    def test_duplicate_target(self):
        self.assertRejects(self.prof(axes={"left.x": "axis1", "right.x": "axis1"}), "axis1 is used by both")
        self.assertRejects(self.prof(buttons={"left.btn.1": "button1", "right.hat.up": "button1"}),
                           "button1 is used by both")

    def test_bad_options(self):
        self.assertRejects(self.prof(axes={"left.x": {"to": "axis1", "deadzone": 1.5}}), "deadzone")
        self.assertRejects(self.prof(axes={"left.x": {"invert": True}}), "missing 'to'")
        self.assertRejects(self.prof(axes={"left.x": {"to": "axis1", "bogus": 1}}), "bogus")

    def test_sections_required_and_device_keys_rejected(self):
        self.assertRejects({"axes": {"left.x": "axis1"}}, "missing sections: hats, buttons")
        self.assertRejects({"axes": {"left.x": "axis1"}, "hats": {}}, "buttons: {}")
        self.assertRejects(dict(self.prof(), grab=True), "belong in settings.yaml")
        self.assertRejects({"axes": {}, "hats": {}, "buttons": {}}, "maps no axes")
        self.assertRejects(dict(self.prof(), bogus=1), "profile.bogus")


HX, HY = 0x10, 0x11   # physical hat axes
EIGHT = {"up": 1, "upright": 2, "right": 3, "downright": 4, "down": 5, "downleft": 6, "left": 7, "upleft": 8}


def report(layout, side, *xy_events):
    """Feed one physical report (hat axis events, then SYN_REPORT); return the virtual events."""
    out = []
    for code, value in xy_events:
        out += map_event(layout, side, EV_ABS, code, value)
    return out + hat_button_events(layout, side)


def pressed(layout):
    return sorted(n for n in range(1, 9) if layout.hat_sent.get(0x120 + n - 1) == 1)


class HatButtonTests(unittest.TestCase):
    def setUp(self):
        self.layout = build_layout(cfg_from({"axes": {}, "hats": {"left.hat": "hat1"}, "buttons": {
            "left.btn.1": "button1", "right.hat.up": "button33", "right.hat.right": "button34",
            "right.hat.down": "button35", "right.hat.left": "button36", "left.hat.up": "button56"}}), CAPS)

    def test_layout_fills_buttons_up_to_highest(self):
        self.assertEqual(len(self.layout.key_codes()), 56)
        self.assertEqual([c[0] for c in self.layout.abs_codes() if c[0] >= 0x10], [0x10, 0x11])

    def test_cardinal_events(self):
        self.assertEqual(report(self.layout, "right", (HY, -1)),
                         [(EV_KEY, 0x2D0, 1), (EV_KEY, 0x2D1, 0), (EV_KEY, 0x2D2, 0), (EV_KEY, 0x2D3, 0)])
        self.assertEqual(report(self.layout, "right", (HY, 0), (HX, 1)),
                         [(EV_KEY, 0x2D0, 0), (EV_KEY, 0x2D1, 1)])

    def test_diagonal_presses_no_cardinal(self):
        report(self.layout, "right", (HY, -1))
        self.assertEqual(report(self.layout, "right", (HX, 1)), [(EV_KEY, 0x2D0, 0)])  # up-right: up released

    def test_hat_as_hat_and_as_button_together(self):
        # left hat is both hat1 and (via left.hat.up) button56; the hat passes diagonals through
        self.assertEqual(report(self.layout, "left", (HX, -1), (HY, -1)),
                         [(EV_ABS, 0x10, -1), (EV_ABS, 0x11, -1), (EV_KEY, 0x2E7, 0)])
        self.assertEqual(report(self.layout, "left", (HX, 0)), [(EV_ABS, 0x10, 0), (EV_KEY, 0x2E7, 1)])


class EightWayTests(unittest.TestCase):
    def setUp(self):
        self.layout = build_layout(cfg_from({"axes": {}, "hats": {}, "buttons": {
            "right.hat.%s" % p: "button%d" % n for p, n in EIGHT.items()}}), CAPS)
        report(self.layout, "right")  # initial report: hat centred

    def test_each_position_presses_exactly_its_button(self):
        positions = {"up": (0, -1), "upright": (1, -1), "right": (1, 0), "downright": (1, 1),
                     "down": (0, 1), "downleft": (-1, 1), "left": (-1, 0), "upleft": (-1, -1)}
        for name, (x, y) in positions.items():
            report(self.layout, "right", (HX, x), (HY, y))
            self.assertEqual(pressed(self.layout), [EIGHT[name]], name)
        report(self.layout, "right", (HX, 0), (HY, 0))
        self.assertEqual(pressed(self.layout), [])

    def test_no_transient_press_between_x_and_y(self):
        report(self.layout, "right", (HY, -1))                       # up
        events = report(self.layout, "right", (HX, 1), (HY, 0))      # straight to right, x first
        self.assertNotIn((EV_KEY, 0x120 + EIGHT["upright"] - 1, 1), events)
        self.assertEqual(pressed(self.layout), [EIGHT["right"]])

    def test_hat_as_hat_passes_diagonals(self):
        layout = build_layout(cfg_from({"axes": {}, "hats": {"right.hat": "hat1"}, "buttons": {}}), CAPS)
        self.assertEqual(report(layout, "right", (HX, 1), (HY, -1)), [(EV_ABS, 0x10, 1), (EV_ABS, 0x11, -1)])

    def test_names(self):
        for bad in ("right.hat.middle", "right.hat.up-right", "right.hat.rightup"):
            with self.assertRaises(config.ConfigError, msg=bad):
                config.validate_profile({"axes": {}, "hats": {}, "buttons": {bad: "button1"}})


class X4ProfileTests(unittest.TestCase):

    def test_x4_profile(self):
        layout = build_layout(cfg_from(shipped("x4.yaml")), CAPS)
        self.assertEqual(len(layout.hats), 1)
        self.assertEqual(len(layout.key_codes()), 36)


if __name__ == "__main__":
    unittest.main()
