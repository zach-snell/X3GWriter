"""Minimal stand-ins for Cura's UM framework, so X3GWriter can be imported and
exercised outside Cura.

Only the surface X3GWriter actually touches is modelled. Importing this module
installs the stubs into sys.modules, so it must be imported before X3GWriter.
"""

import enum
import sys
import types


class _OutputMode(enum.IntEnum):
    TextMode = 0
    BinaryMode = 1


class MeshWriter:
    OutputMode = _OutputMode

    def __init__(self, *args, **kwargs):
        pass


class _Logger:
    records = []

    @classmethod
    def log(cls, level, message, *args):
        cls.records.append((level, message % args if args else message))


class FakeStack:
    """A container stack whose settings come from a plain dict.

    getProperty returns None for anything absent, which is exactly how Cura
    behaves for a setting that no longer exists - the behaviour the
    max_feedrate_z_override fallback depends on.
    """

    def __init__(self, settings, metadata=None):
        self._settings = dict(settings)
        self._metadata = dict(metadata or {})

    def getProperty(self, key, _prop):
        return self._settings.get(key)

    def getMetaDataEntry(self, key, default=None):
        return self._metadata.get(key, default)


class FakeApplication:
    _instance = None

    def __init__(self, global_stack, extruder_stacks):
        self._global = global_stack
        self._extruders = extruder_stacks

    @classmethod
    def install(cls, global_stack, extruder_stacks):
        cls._instance = cls(global_stack, extruder_stacks)
        return cls._instance

    @classmethod
    def getInstance(cls):
        return cls._instance

    def getGlobalContainerStack(self):
        return self._global

    def getExtruderManager(self):
        extruders = self._extruders

        class _Manager:
            def getActiveExtruderStacks(self):
                return extruders

        return _Manager()


def install():
    """Insert the stub modules into sys.modules."""
    um = types.ModuleType("UM")

    app_mod = types.ModuleType("UM.Application")
    app_mod.Application = FakeApplication

    mesh_mod = types.ModuleType("UM.Mesh")
    writer_mod = types.ModuleType("UM.Mesh.MeshWriter")
    writer_mod.MeshWriter = MeshWriter
    mesh_mod.MeshWriter = writer_mod

    logger_mod = types.ModuleType("UM.Logger")
    logger_mod.Logger = _Logger

    registry_mod = types.ModuleType("UM.PluginRegistry")
    registry_mod.PluginRegistry = types.SimpleNamespace(getInstance=lambda: None)

    platform_mod = types.ModuleType("UM.Platform")

    class _Platform:
        _os = "osx"

        @classmethod
        def isWindows(cls):
            return cls._os == "windows"

        @classmethod
        def isOSX(cls):
            return cls._os == "osx"

        @classmethod
        def isLinux(cls):
            return cls._os == "linux"

    # The plugin does `import UM.Platform` then `UM.Platform.Platform.isOSX()`,
    # so the module attribute must be the class itself, not another namespace.
    platform_mod.Platform = _Platform

    um.Application = app_mod
    um.Mesh = mesh_mod
    um.Logger = logger_mod
    um.PluginRegistry = registry_mod
    um.Platform = platform_mod

    sys.modules.update({
        "UM": um,
        "UM.Application": app_mod,
        "UM.Mesh": mesh_mod,
        "UM.Mesh.MeshWriter": writer_mod,
        "UM.Logger": logger_mod,
        "UM.PluginRegistry": registry_mod,
        "UM.Platform": platform_mod,
    })
    return _Platform
