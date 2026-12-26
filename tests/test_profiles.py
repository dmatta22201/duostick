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
X4 = open(os.path.join(ROOT, "config", "x4.yaml")).read()
SETTINGS = open(os.path.join(ROOT, "config", "settings.yaml")).read()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": t + "/cfg", "XDG_STATE_HOME": t + "/state",
                                                "XDG_RUNTIME_DIR": t + "/run"})
        self.env.start()
        self.dir = config.config_dir()
        os.makedirs(self.dir)
        self.settings(SETTINGS)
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

    def settings_without(self, key):
        lines = SETTINGS.split("\n")
        if key == "sticks":
            i = next(n for n, l in enumerate(lines) if l.startswith("sticks:"))
            del lines[i:i + 3]
        else:
            lines = [l for l in lines if not l.startswith(key + ":")]
        self.settings("\n".join(lines))


class DeviceSettings(Base):
    def test_settings_apply_to_every_profile(self):
        self.settings(SETTINGS.replace('"Duostick Virtual Joystick"', '"Shared"').replace("grab: true", "grab: false"))
        for name, text in (("config.yaml", GOOD), ("x4.yaml", X4)):
            cfg = config.load(self.put(name, text))
            self.assertEqual(cfg["device_name"], "Shared")
            self.assertFalse(cfg["grab"])

    def test_missing_settings_file_is_an_error(self):
        os.remove(config.settings_path())
        with self.assertRaises(config.ConfigError) as cm:
            config.load(self.put("config.yaml"))
        self.assertIn("settings.yaml not found", str(cm.exception))

    def test_each_device_key_is_required(self):
        for key in config.SETTINGS_REQUIRED:
            self.settings_without(key)
            with self.assertRaises(config.ConfigError, msg=key) as cm:
                config.load(self.put("config.yaml"))
            self.assertIn("missing required key: %s" % key, str(cm.exception))

    def test_bad_device_setting_names_settings_file(self):
        self.settings(SETTINGS.replace("grab: true", "grab: maybe"))
        with self.assertRaises(config.ConfigError) as cm:
            config.load(self.put("config.yaml"))
        self.assertIn("settings.yaml", str(cm.exception))
        self.assertIn("grab", str(cm.exception))

    def test_device_key_in_profile_is_an_error(self):
        with self.assertRaises(config.ConfigError) as cm:
            config.load(self.put("old.yaml", "grab: true\n" + GOOD))
        self.assertIn("belong in settings.yaml", str(cm.exception))

    def test_repo_files_valid_and_profiles_have_no_device_keys(self):
        import yaml
        for n in os.listdir(os.path.join(ROOT, "config")):
            if n.endswith(".yaml") and n != "settings.yaml":
                raw = yaml.safe_load(open(os.path.join(ROOT, "config", n)))
                self.assertFalse(set(raw) & set(config.DEVICE_KEYS), n)
                config.load(os.path.join(ROOT, "config", n))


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
        with self.assertRaises(config.ConfigError):
            config.resolve_profile("settings")
        with self.assertRaises(config.ConfigError):
            config.resolve_profile(os.path.join(self.dir, "settings.yaml"))

    def test_list_profiles_ignores_settings_and_backups(self):
        for n in ("b.yaml", "a.yml", "a.yml.bak", "notes.txt", "c.yaml.tmp"):
            self.put(n)
        self.assertEqual(config.list_profiles(), ["a.yml", "b.yaml"])


class Settings(Base):
    def test_values(self):
        self.settings(SETTINGS.replace("default_profile: config.yaml", "default_profile: x4.yaml")
                      .replace("startup_profile: default", "startup_profile: last"))
        self.assertEqual(config.load_settings(), {"default_profile": "x4.yaml", "startup_profile": "last"})

    def test_bad_values(self):
        for old, new in (("startup_profile: default", "startup_profile: sometimes"),
                         ("default_profile: config.yaml", "default_profile: 3"),
                         ("grab: true", "grab: true\nbogus: 1"),
                         ("grab: true", "grab: [")):
            self.settings(SETTINGS.replace(old, new))
            with self.assertRaises(config.ConfigError, msg=new):
                config.load_settings()

    def test_missing_file_is_an_error(self):
        os.remove(config.settings_path())
        with self.assertRaises(config.ConfigError):
            config.load_settings()


class Startup(Base):
    def setUp(self):
        super().setUp()
        self.cfgp = self.put("config.yaml")
        self.x4 = self.put("x4.yaml", X4)

    def test_default(self):
        self.assertEqual(config.resolve_startup()[0], self.cfgp)
        self.assertEqual(config.active_path(), self.cfgp)

    def test_session_wins(self):
        config.set_active(self.x4)
        self.assertEqual(config.resolve_startup()[0], self.x4)

    def test_set_active_writes_both_files(self):
        config.set_active(self.x4)
        with open(config.state_file()) as f:
            self.assertEqual(f.read().strip(), self.x4)
        with open(config.session_file()) as f:
            self.assertEqual(f.read().strip(), self.x4)

    def test_new_session_uses_default_when_startup_default(self):
        config.set_active(self.x4)
        os.remove(config.session_file())  # what a logout does
        self.assertEqual(config.resolve_startup()[0], self.cfgp)

    def test_new_session_uses_last_when_configured(self):
        self.settings(SETTINGS.replace("startup_profile: default", "startup_profile: last"))
        config.set_active(self.x4)
        os.remove(config.session_file())
        self.assertEqual(config.resolve_startup()[0], self.x4)

    def test_no_runtime_dir(self):
        del os.environ["XDG_RUNTIME_DIR"]
        config.set_active(self.x4)
        self.assertTrue(os.path.exists(config.state_file()))
        self.assertEqual(config.resolve_startup()[0], self.cfgp)

    def test_invalid_session_profile_falls_back_to_default(self):
        config.set_active(self.x4)
        open(self.x4, "w").write("axes: [\n")
        self.assertEqual(config.resolve_startup()[0], self.cfgp)

    def test_missing_default_profile_is_an_error(self):
        os.remove(self.cfgp)
        with self.assertRaises(config.ConfigError) as cm:
            config.resolve_startup()
        self.assertIn("config.yaml", str(cm.exception))
        with self.assertRaises(config.ConfigError):
            config.load(None)

    def test_invalid_default_profile_is_an_error(self):
        open(self.cfgp, "w").write("axes: 3\nhats: {}\nbuttons: {}\n")
        with self.assertRaises(config.ConfigError) as cm:
            config.resolve_startup()
        self.assertIn("axes", str(cm.exception))

    def test_bad_settings_are_an_error(self):
        self.settings(SETTINGS.replace("startup_profile: default", "startup_profile: nope"))
        with self.assertRaises(config.ConfigError):
            config.resolve_startup()

    def test_default_profile_setting(self):
        self.settings(SETTINGS.replace("default_profile: config.yaml", "default_profile: x4.yaml"))
        self.assertEqual(config.resolve_startup()[0], self.x4)

    def test_load_none_uses_startup_profile(self):
        config.set_active(self.x4)
        self.assertEqual(len(config.load(None)["hats"]), 1)


class Cli(Base):
    def setUp(self):
        super().setUp()
        self.cfgp = self.put("config.yaml")
        self.x4 = self.put("x4.yaml", X4)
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
        self.restart_mock.assert_called_once()

    def test_invalid_profile_changes_nothing(self):
        self.put("bad.yaml", "axes: [\n")
        self.put("bad2.yaml", "axes:\n  left.nope: axis1\nhats: {}\nbuttons: {}\n")
        for name in ("bad", "bad2", "missing"):
            with self.assertRaises(SystemExit):
                self.run_cli("--config", name)
        self.assertFalse(os.path.exists(config.state_file()))
        self.restart_mock.assert_not_called()

    def test_dry_run_does_not_activate(self):
        with mock.patch.object(cli, "cmd_dry_run") as dr:
            self.run_cli("--config", "x4", "--dry-run")
        dr.assert_called_once()
        self.assertEqual(len(dr.call_args[0][0]["hats"]), 1)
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
        before = config.sticks_summary(open(config.settings_path()).read())
        self.run_cli("--swap-sides")
        after = config.sticks_summary(open(config.settings_path()).read())
        self.assertEqual(after, {"left": before["right"], "right": before["left"]})
        self.assertEqual(open(self.cfgp).read(), GOOD)
        self.restart_mock.assert_called_once()
        for p in (self.cfgp, self.x4):
            self.assertEqual(config.load(p)["sticks"]["left"]["phys"], before["right"])

    def test_profiles_listing(self):
        config.set_active(self.x4)
        out = self.run_cli("--profiles")
        self.assertIn("* x4.yaml  (active)", out)
        self.assertIn("config.yaml  (default)", out)

    def test_missing_settings_reports_error(self):
        os.remove(config.settings_path())
        for args in (["--profiles"], ["--dry-run"], ["--status"]):
            with self.assertRaises(SystemExit) as cm:
                self.run_cli(*args)
            self.assertIn("settings.yaml not found", str(cm.exception.code), args)
        self.assertFalse(os.path.exists(config.settings_path()))  # nothing is created


if __name__ == "__main__":
    unittest.main()
