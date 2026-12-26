import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock
from duostick import __main__ as cli
from duostick import config
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOOD = open(os.path.join(ROOT, "config", "config.yaml")).read()
class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": t + "/cfg", "XDG_STATE_HOME": t + "/state",
                                                "XDG_RUNTIME_DIR": t + "/run"})
        self.env.start()
        self.dir = config.config_dir()
        os.makedirs(self.dir)
        self.cwd = os.getcwd()
        os.chdir(t)
    def tearDown(self):
        os.chdir(self.cwd)
        self.env.stop()
        self.tmp.cleanup()
    def put(self, name, text=GOOD):
        p = os.path.join(self.dir, name)
        with open(p, "w") as f:
            f.write(text)
        return p
    def settings(self, text):
        self.put("settings.yaml", text)
LEGACY = """device_name: "Old Name"
grab: false
swap_sides: false
sticks:
  left:  { phys: "A/" }
  right: { phys: "B/" }
"""
class DeviceSettings(Base):
    def test_settings_apply_to_every_profile(self):
        self.settings('device_name: "Shared"\ngrab: false\nsticks:\n  left:  { phys: "L/" }\n  right: { phys: "R/" }\n')
        for name in ("config.yaml", "x4.yaml"):
            cfg = config.load(self.put(name))
            self.assertEqual(cfg["device_name"], "Shared")
            self.assertFalse(cfg["grab"])
            self.assertEqual(cfg["sticks"]["left"]["phys"], "L/")
    def test_settings_win_over_legacy_profile_keys(self):
        self.settings('device_name: "Shared"\n')
        cfg = config.load(self.put("old.yaml", LEGACY))
        self.assertEqual(cfg["device_name"], "Shared")       # settings wins
        self.assertFalse(cfg["grab"])                        # not in settings: profile value used
        self.assertEqual(cfg["sticks"]["right"]["phys"], "B/")
    def test_no_device_keys_anywhere_gives_defaults(self):
        self.settings("default_profile: config.yaml\n")
        cfg = config.load(self.put("config.yaml"))
        self.assertEqual(cfg["device_name"], config.DEFAULT_NAME)
        self.assertEqual(cfg["sticks"]["left"]["phys"], config.DEFAULT_STICKS["left"]["phys"])
    def test_bad_device_setting_names_settings_file(self):
        self.settings("grab: maybe\n")
        with self.assertRaises(config.ConfigError) as cm:
            config.load(self.put("config.yaml"))
        self.assertIn("settings.yaml", str(cm.exception))
        self.assertIn("grab", str(cm.exception))
    def test_repo_profiles_have_no_device_keys(self):
        import yaml
        for n in os.listdir(os.path.join(ROOT, "config")):
            if n.endswith(".yaml") and n != "settings.yaml":
                raw = yaml.safe_load(open(os.path.join(ROOT, "config", n)))
                self.assertFalse(set(raw) & set(config.DEVICE_KEYS), n)
class ResolveProfile(Base):
    def test_bare_name_forms(self):
        p = self.put("x4.yaml")
        self.assertEqual(config.resolve_profile("x4.yaml"), p)
        self.assertEqual(config.resolve_profile("x4"), p)
        q = self.put("elite.yml")
        self.assertEqual(config.resolve_profile("elite"), q)
    def test_path_forms(self):
        p = self.put("x4.yaml")
        self.assertEqual(config.resolve_profile(p), p)
        with self.assertRaises(config.ConfigError):
            config.resolve_profile("/nonexistent/dir/a.yaml")
    def test_cwd_fallback(self):
        open("local.yaml", "w").write(GOOD)
        self.assertEqual(config.resolve_profile("local.yaml"), os.path.abspath("local.yaml"))
    def test_config_dir_wins_over_cwd(self):
        p = self.put("a.yaml")
        open("a.yaml", "w").write(GOOD)
        self.assertEqual(config.resolve_profile("a.yaml"), p)
    def test_not_found_lists_profiles(self):
        self.put("x4.yaml")
        self.put("config.yaml")
        with self.assertRaises(config.ConfigError) as cm:
            config.resolve_profile("nosuch")
        self.assertIn("config.yaml, x4.yaml", str(cm.exception))
    def test_settings_rejected(self):
        self.settings("default_profile: config.yaml\n")
        with self.assertRaises(config.ConfigError):
            config.resolve_profile("settings")
        with self.assertRaises(config.ConfigError):
            config.resolve_profile(os.path.join(self.dir, "settings.yaml"))
    def test_list_profiles_ignores_settings_and_backups(self):
        for n in ("b.yaml", "a.yml", "settings.yaml", "a.yml.bak", "notes.txt", "c.yaml.tmp"):
            self.put(n)
        self.assertEqual(config.list_profiles(), ["a.yml", "b.yaml"])
class Settings(Base):
    def test_missing_file_gives_defaults(self):
        self.assertEqual(config.load_settings(), {"default_profile": "config.yaml", "startup_profile": "default"})
    def test_values(self):
        self.settings("default_profile: x4.yaml\nstartup_profile: last\n")
        self.assertEqual(config.load_settings(), {"default_profile": "x4.yaml", "startup_profile": "last"})
    def test_bad_values(self):
        for text in ("startup_profile: sometimes\n", "default_profile: 3\n", "bogus: 1\n", "a: [\n", "- x\n"):
            self.settings(text)
            with self.assertRaises(config.ConfigError, msg=text):
                config.load_settings()
    def test_ensure_creates_once_and_never_overwrites(self):
        self.assertTrue(config.ensure_settings())
        self.assertEqual(config.load_settings(), {"default_profile": "config.yaml", "startup_profile": "default"})
        self.settings("default_profile: mine.yaml\n")
        self.assertFalse(config.ensure_settings())
        self.assertEqual(config.load_settings()["default_profile"], "mine.yaml")
    def test_repo_files_valid(self):
        self.assertEqual(open(os.path.join(ROOT, "config", "settings.yaml")).read(), config.DEFAULT_SETTINGS_TEXT)
        config.load(os.path.join(ROOT, "config", "config.yaml"))
        x4 = config.load(os.path.join(ROOT, "config", "x4.yaml"))
        self.assertNotIn("ABS_HAT1", x4["hats"])
        self.assertEqual([x4["buttons"][n] for n in (33, 34, 35, 36)],
                         ["right.hat.up", "right.hat.right", "right.hat.down", "right.hat.left"])
class Startup(Base):
    def setUp(self):
        super().setUp()
        self.cfgp = self.put("config.yaml")
        self.x4 = self.put("x4.yaml")
    def test_default(self):
        self.assertEqual(config.resolve_startup()[0], self.cfgp)
        self.assertEqual(config.active_path(), self.cfgp)
    def test_session_wins(self):
        config.set_active(self.x4)
        self.assertEqual(config.resolve_startup()[0], self.x4)
    def test_set_active_writes_both_files(self):
        config.set_active(self.x4)
        self.assertEqual(open(config.state_file()).read().strip(), self.x4)
        self.assertEqual(open(config.session_file()).read().strip(), self.x4)
        self.assertEqual(config.read_active_state(), self.x4)
    def test_new_session_uses_default_when_startup_default(self):
        config.set_active(self.x4)
        os.remove(config.session_file())  # what a logout does
        self.assertEqual(config.resolve_startup()[0], self.cfgp)
    def test_new_session_uses_last_when_configured(self):
        self.settings("startup_profile: last\n")
        config.set_active(self.x4)
        os.remove(config.session_file())
        self.assertEqual(config.resolve_startup()[0], self.x4)
    def test_no_runtime_dir(self):
        del os.environ["XDG_RUNTIME_DIR"]
        config.set_active(self.x4)
        self.assertTrue(os.path.exists(config.state_file()))
        self.assertEqual(config.resolve_startup()[0], self.cfgp)
    def test_invalid_session_profile_falls_back(self):
        config.set_active(self.x4)
        open(self.x4, "w").write("grab: [\n")
        self.assertEqual(config.resolve_startup()[0], self.cfgp)
        self.assertEqual(config.active_path(), self.x4)  # unchecked: still the file being edited
    def test_missing_session_target_falls_back(self):
        config.set_active(self.x4)
        os.remove(self.x4)
        self.assertEqual(config.resolve_startup()[0], self.cfgp)
    def test_default_profile_setting(self):
        self.settings("default_profile: x4.yaml\n")
        self.assertEqual(config.resolve_startup()[0], self.x4)
    def test_bad_settings_use_config_yaml(self):
        self.settings("startup_profile: nope\n")
        self.assertEqual(config.resolve_startup()[0], self.cfgp)
    def test_nothing_usable_gives_builtin_defaults(self):
        os.remove(self.cfgp)
        self.assertIsNone(config.resolve_startup()[0])
        self.assertEqual(config.load(None), config.validate(None))
    def test_invalid_default_gives_builtin_defaults(self):
        open(self.cfgp, "w").write("axes: 3\n")
        self.assertIsNone(config.resolve_startup()[0])
    def test_load_none_uses_startup_profile(self):
        self.put("x4.yaml", "device_name: from-x4\n")
        config.set_active(self.x4)
        self.assertEqual(config.load(None)["device_name"], "from-x4")
class Cli(Base):
    def setUp(self):
        super().setUp()
        self.cfgp = self.put("config.yaml")
        self.x4 = self.put("x4.yaml")
        self.restart = mock.patch.object(cli, "_restart_if_running")
        self.restart_mock = self.restart.start()
    def tearDown(self):
        self.restart.stop()
        super().tearDown()
    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli.main(list(args))
        return out.getvalue()
    def test_activate_writes_state_and_restarts(self):
        out = self.run_cli("--config", "x4")
        self.assertIn(self.x4, out)
        self.assertEqual(config.read_active_state(), self.x4)
        self.assertEqual(config.active_path(), self.x4)
        self.restart_mock.assert_called_once()
    def test_invalid_profile_changes_nothing(self):
        self.put("bad.yaml", "axes: [\n")
        self.put("bad2.yaml", "axes:\n  ABS_X: { source: left.nope }\n")
        for name in ("bad", "bad2", "missing"):
            with self.assertRaises(SystemExit):
                self.run_cli("--config", name)
        self.assertFalse(os.path.exists(config.state_file()))
        self.assertFalse(os.path.exists(config.session_file()))
        self.restart_mock.assert_not_called()
    def test_dry_run_does_not_activate(self):
        with mock.patch.object(cli, "cmd_dry_run") as dr:
            self.run_cli("--config", "x4", "--dry-run")
        dr.assert_called_once()
        self.assertEqual(dr.call_args[0][0]["device_name"], config.load(self.x4)["device_name"])
        self.assertFalse(os.path.exists(config.state_file()))
        self.restart_mock.assert_not_called()
    def test_path_outside_config_dir_runs_foreground_not_activated(self):
        p = os.path.abspath("elsewhere.yaml")
        open(p, "w").write(GOOD)
        with mock.patch("duostick.devices.require_evdev"), mock.patch("duostick.daemon.run") as run:
            self.run_cli("-c", p)
        run.assert_called_once()
        self.assertFalse(os.path.exists(config.state_file()))
    def test_swap_sides_edits_settings_not_profiles(self):
        config.set_active(self.x4)
        self.run_cli("--profiles")  # creates settings.yaml with the default sticks
        before = config.sticks_summary(open(config.settings_path()).read())
        self.run_cli("--swap-sides")
        after = config.sticks_summary(open(config.settings_path()).read())
        self.assertEqual(after, {"left": before["right"], "right": before["left"]})
        self.assertEqual(open(self.cfgp).read(), GOOD)
        self.assertEqual(open(self.x4).read(), GOOD)
        self.restart_mock.assert_called_once()
        # every profile now uses the swapped ports
        for p in (self.cfgp, self.x4):
            self.assertEqual(config.load(p)["sticks"]["left"]["phys"], before["right"])
    def test_swap_sides_legacy_profile_without_settings_sticks(self):
        self.settings("default_profile: config.yaml\n")
        legacy = self.put("old.yaml", LEGACY)
        config.set_active(legacy)
        self.run_cli("--swap-sides")
        self.assertEqual(config.sticks_summary(open(legacy).read()), {"left": "B/", "right": "A/"})
        self.restart_mock.assert_called_once()
    def test_profiles_and_status_listing(self):
        config.set_active(self.x4)
        out = self.run_cli("--profiles")
        self.assertIn("* x4.yaml  (active)", out)
        self.assertIn("config.yaml  (default)", out)
        self.assertNotIn("settings.yaml", out.split("Switch")[0].split("Profiles in")[1].split("\n", 1)[1])
    def test_first_run_creates_settings(self):
        self.assertFalse(os.path.exists(config.settings_path()))
        self.run_cli("--profiles")
        self.assertTrue(os.path.exists(config.settings_path()))
if __name__ == "__main__":
    unittest.main()
