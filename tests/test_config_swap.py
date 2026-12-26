import os
import tempfile
import unittest

import yaml

from duostick import config

SAMPLE = '''# comment
swap_sides: false
sticks:
  left:  { phys: "usb-0000:0e:00.3-4.4/" }   # port A
  right: { phys: "usb-0000:0e:00.3-4.3/" }
grab: true
'''


class SwapTests(unittest.TestCase):
    def test_swap_exchanges_and_preserves_rest(self):
        out = config.swap_stick_text(SAMPLE)
        self.assertEqual(config.sticks_summary(out),
                         {"left": "usb-0000:0e:00.3-4.3/", "right": "usb-0000:0e:00.3-4.4/"})
        self.assertIn("# comment", out)
        self.assertIn("# port A", out)
        self.assertIn("grab: true", out)
        self.assertEqual(config.swap_stick_text(out), SAMPLE)

    def test_set_values_clears_swap_flag(self):
        t = SAMPLE.replace("swap_sides: false", "swap_sides: true")
        out = config.set_stick_values(t, {"left": '{ phys: "a/" }', "right": '{ phys: "b/" }'}, True)
        self.assertIn("swap_sides: false", out)
        self.assertEqual(config.sticks_summary(out), {"left": "a/", "right": "b/"})

    def test_missing_sticks_raises(self):
        with self.assertRaises(config.ConfigError):
            config.swap_stick_text("grab: true\n")

    def test_rewrite_file_makes_backup(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "settings.yaml")
            open(p, "w").write(SAMPLE)
            config.rewrite_file(p, config.swap_stick_text)
            self.assertEqual(open(p + ".bak").read(), SAMPLE)
            self.assertNotEqual(open(p).read(), SAMPLE)
            self.assertEqual(yaml.safe_load(open(p))["sticks"]["left"]["phys"], "usb-0000:0e:00.3-4.3/")


if __name__ == "__main__":
    unittest.main()
