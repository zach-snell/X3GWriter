#!/usr/bin/env python3
"""Static checks for X3GWriter. Run by CI; safe to run locally.

Cura's own modules are not importable outside Cura, so everything here works on
the AST and on the metadata files rather than by importing the plugin.

    python3 tools/verify.py
"""

import ast
import json
import pathlib
import re
import sys
import warnings

ROOT = pathlib.Path(__file__).resolve().parent.parent
failures = []


def check(name, ok, detail=""):
    # Only show detail on failure - printing "a != a" next to a PASS reads as a
    # contradiction.
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  - {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(name)


# --- 1. the source parses with no SyntaxWarning -------------------------------
# Python 3.12 turns invalid escape sequences in non-raw docstrings into visible
# warnings on every Cura launch. Treat them as errors so they cannot come back.

src = (ROOT / "X3GWriter.py").read_text()
with warnings.catch_warnings():
    warnings.simplefilter("error", SyntaxWarning)
    try:
        tree = ast.parse(src)
        check("X3GWriter.py parses with no SyntaxWarning", True)
    except (SyntaxError, SyntaxWarning) as e:
        tree = ast.parse(src)  # reparse permissively so later checks still run
        check("X3GWriter.py parses with no SyntaxWarning", False, str(e))


# --- 2. write() absorbs unknown keywords --------------------------------------
# Cura 5.11.0 began passing mime_type to every writer. Without **kwargs, saving
# fails outright. This is the regression this fork exists to fix.

fn = next((n for n in ast.walk(tree)
           if isinstance(n, ast.FunctionDef) and n.name == "write"), None)
check("write() exists", fn is not None)
if fn:
    check("write() accepts **kwargs (Cura 5.11+ mime_type)",
          fn.args.kwarg is not None,
          "add **kwargs to the signature" if fn.args.kwarg is None else "")


# --- 3. plugin.json agrees with CMakeLists.txt --------------------------------
# plugin.json is committed so the repo can be cloned straight into Cura's
# plugins folder, but CMake generates its own from plugin.json.in. If the two
# disagree, a source install and a packaged install behave differently.

cmake = (ROOT / "CMakeLists.txt").read_text()
manifest = json.loads((ROOT / "plugin.json").read_text())


def cmake_var(name):
    m = re.search(rf'set\({name} "?([^"\)\s]+)"?', cmake)
    return m.group(1) if m else None


major, minor, patch = (cmake_var(f"X3GWRITER_VERSION_{p}") for p in ("MAJOR", "MINOR", "PATCH"))
expected_version = f"4.{major}.{minor}.{patch}"
check("plugin.json version matches CMakeLists",
      manifest.get("version") == expected_version,
      f"{manifest.get('version')} != {expected_version}")

expected_sdks = (cmake_var("X3GWRITER_SUPPORTED_SDKS") or "").split(";")
check("plugin.json supported_sdk_versions matches CMakeLists",
      manifest.get("supported_sdk_versions") == expected_sdks,
      f"{manifest.get('supported_sdk_versions')} != {expected_sdks}")


# --- 4. the machine id this fork cares about is present -----------------------
# The FlashForge Creator Pro is wired up as "fcp" on both sides: Cura's printer
# definition sets machine_x3g_variant, and gpx accepts -m fcp.

check('known_machines contains "fcp" (FlashForge Creator Pro)',
      '"fcp"' in src)


print()
if failures:
    print(f"{len(failures)} check(s) failed")
    sys.exit(1)
print("all checks passed")
