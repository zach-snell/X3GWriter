"""Tests for X3GWriter.

Focused on write_cfg(), which translates Cura settings into the GPX config that
determines steps-per-mm, feedrates, endstop directions and temperatures. A bug
there does not raise - it silently produces a printer that moves wrong, which is
the hardest kind of breakage to notice.

Stdlib unittest only, so CI needs no dependencies:

    python3 -m unittest discover -s tests -v
"""

import configparser
import inspect
import io
import math
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import um_stub  # noqa: E402  - must install stubs before importing the plugin

FakePlatform = um_stub.install()

import X3GWriter as x3g_module  # noqa: E402


# A FlashForge Creator Pro-shaped settings set. Values are plausible rather than
# authoritative; the tests assert on transformations, not on these numbers.
GLOBAL_SETTINGS = {
    "machine_gcode_flavor": "Makerbot",
    "machine_extruder_count": 2,
    "material_bed_temperature": 60,
    "machine_max_feedrate_x": 150,
    "machine_max_feedrate_y": 150,
    "machine_max_feedrate_z": 20,
    "machine_steps_per_mm_x": 88.573186,
    "machine_steps_per_mm_y": 88.573186,
    "machine_steps_per_mm_z": 400,
    "machine_endstop_positive_direction_x": True,
    "machine_endstop_positive_direction_y": True,
    "machine_endstop_positive_direction_z": False,
    "speed_travel": 100,
    # max_feedrate_z_override deliberately absent: it no longer exists in
    # Cura 5.13's fdmprinter, so getProperty returns None.
}

EXTRUDER_SETTINGS = {
    "material_diameter": 1.75,
    "material_print_temperature": 205,
    "material_standby_temperature": 175,
    "material_bed_temperature": 60,
    "machine_max_feedrate_e": 45,
    "machine_steps_per_mm_e": 96.275,
    "machine_feeder_wheel_diameter": 10.56,
    "machine_heated_bed": True,
    "machine_nozzle_size": 0.4,
}


def build_cfg(global_overrides=None, extruder_count=2):
    """Run write_cfg() against a fake Cura and return the parsed result."""
    settings = dict(GLOBAL_SETTINGS)
    settings.update(global_overrides or {})
    settings["machine_extruder_count"] = extruder_count

    global_stack = um_stub.FakeStack(settings, {"machine_x3g_variant": "fcp"})
    extruders = [um_stub.FakeStack(EXTRUDER_SETTINGS) for _ in range(extruder_count)]
    um_stub.FakeApplication.install(global_stack, extruders)

    stream = io.StringIO()
    x3g_module.X3GWriter().write_cfg(stream)
    stream.seek(0)
    parser = configparser.ConfigParser()
    parser.read_string(stream.read())
    return parser


class TestWriteCfg(unittest.TestCase):
    def test_feedrates_converted_to_mm_per_minute(self):
        """Cura works in mm/s, GPX in mm/min. Getting this wrong is a 60x error."""
        cfg = build_cfg()
        self.assertEqual(cfg["x"]["max_feedrate"], str(150 * 60))
        self.assertEqual(cfg["y"]["max_feedrate"], str(150 * 60))
        self.assertEqual(cfg["x"]["home_feedrate"], str(100 * 60))
        self.assertEqual(cfg["a"]["max_feedrate"], str(45 * 60))

    def test_z_feedrate_falls_back_when_override_absent(self):
        """max_feedrate_z_override was removed from Cura's fdmprinter.

        getProperty returns None for it, and write_cfg must fall back to
        machine_max_feedrate_z rather than multiplying None by 60.
        """
        cfg = build_cfg()
        self.assertEqual(cfg["z"]["max_feedrate"], str(20 * 60))

    def test_z_override_is_used_when_present(self):
        cfg = build_cfg({"max_feedrate_z_override": 5})
        self.assertEqual(cfg["z"]["max_feedrate"], str(5 * 60))

    def test_endstop_direction_is_inverted(self):
        """GPX writes 0 for a positive-direction endstop, 1 for negative."""
        cfg = build_cfg()
        self.assertEqual(cfg["x"]["endstop"], "0")   # positive direction True
        self.assertEqual(cfg["z"]["endstop"], "1")   # positive direction False

    def test_gcode_flavor_mapping(self):
        self.assertEqual(build_cfg()["printer"]["gcode_flavor"], "makerbot")
        cfg = build_cfg({"machine_gcode_flavor": "RepRap (Marlin/Sprinter)"})
        self.assertEqual(cfg["printer"]["gcode_flavor"], "reprap")

    def test_motor_steps_formula(self):
        """Steps for one full revolution of the feeder wheel."""
        expected = (EXTRUDER_SETTINGS["machine_feeder_wheel_diameter"]
                    * math.pi
                    * EXTRUDER_SETTINGS["machine_steps_per_mm_e"])
        self.assertEqual(build_cfg()["a"]["motor_steps"], str(expected))

    def test_second_extruder_sections_present_when_dual(self):
        """The two-colour case: sections b and left must exist."""
        cfg = build_cfg(extruder_count=2)
        self.assertIn("b", cfg)
        self.assertIn("left", cfg)
        self.assertEqual(cfg["left"]["active_temperature"], "205")
        self.assertEqual(cfg["left"]["standby_temperature"], "175")

    def test_second_extruder_sections_absent_when_single(self):
        cfg = build_cfg(extruder_count=1)
        self.assertNotIn("b", cfg)
        self.assertNotIn("left", cfg)

    def test_machine_section(self):
        cfg = build_cfg()
        self.assertEqual(cfg["machine"]["extruder_count"], "2")
        self.assertEqual(cfg["machine"]["nozzle_diameter"], "0.4")


class TestCuraCompatibility(unittest.TestCase):
    def test_write_accepts_mime_type_keyword(self):
        """Cura 5.11.0 passes mime_type to every writer.

        Without **kwargs this raises TypeError and saving fails outright. Bind
        the signature rather than calling, since a real call would shell out.
        """
        sig = inspect.signature(x3g_module.X3GWriter.write)
        try:
            sig.bind(None, "stream", "nodes", mime_type="application/x3g")
        except TypeError as e:
            self.fail(f"write() rejects Cura 5.11+ mime_type keyword: {e}")

    def test_write_tolerates_future_keywords(self):
        """**kwargs, not an explicit mime_type parameter, so the next addition
        does not break it again."""
        sig = inspect.signature(x3g_module.X3GWriter.write)
        sig.bind(None, "stream", "nodes", some_future_kwarg=1)


class TestMachineSelection(unittest.TestCase):
    def test_creator_pro_variant_resolves(self):
        """machine_x3g_variant "fcp" must survive into the gpx invocation."""
        global_stack = um_stub.FakeStack(GLOBAL_SETTINGS, {"machine_x3g_variant": "fcp"})
        um_stub.FakeApplication.install(global_stack, [um_stub.FakeStack(EXTRUDER_SETTINGS)])
        self.assertEqual(x3g_module.X3GWriter().gpx_machine(), "fcp")

    def test_unknown_variant_is_rejected(self):
        global_stack = um_stub.FakeStack(GLOBAL_SETTINGS, {"machine_x3g_variant": "nonsense"})
        um_stub.FakeApplication.install(global_stack, [um_stub.FakeStack(EXTRUDER_SETTINGS)])
        self.assertIsNone(x3g_module.X3GWriter().gpx_machine())

    def _stub_binary(self, name):
        """Drop a stand-in binary next to the module and clean it up after.

        gpx_executable() resolves relative to its own __file__ and chmods the
        result, so the file has to genuinely exist there. Real binaries are
        gitignored and built by CI, hence the stand-in.
        """
        target = pathlib.Path(x3g_module.__file__).resolve().parent / name
        existed = target.exists()
        if not existed:
            target.write_bytes(b"")
            self.addCleanup(target.unlink)
        return target

    def test_macos_prefers_gpx_macos_over_gpx(self):
        """On macOS the universal binary is shipped as gpx_macos, and that name
        must win over the generic gpx."""
        FakePlatform._os = "osx"
        self._stub_binary("gpx")
        self._stub_binary("gpx_macos")
        self.assertTrue(x3g_module.X3GWriter().gpx_executable().endswith("gpx_macos"))

    def test_macos_falls_back_to_gpx_when_no_macos_binary(self):
        FakePlatform._os = "osx"
        self._stub_binary("gpx")
        macos = pathlib.Path(x3g_module.__file__).resolve().parent / "gpx_macos"
        if macos.exists():
            self.skipTest("a real gpx_macos is present; fallback not observable")
        self.assertTrue(x3g_module.X3GWriter().gpx_executable().endswith("gpx"))

    def test_linux_uses_plain_gpx(self):
        FakePlatform._os = "linux"
        self._stub_binary("gpx")
        self.assertTrue(x3g_module.X3GWriter().gpx_executable().endswith("gpx"))


if __name__ == "__main__":
    unittest.main()
