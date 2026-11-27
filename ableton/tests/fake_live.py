"""A minimal fake of Live's ableton.v2 framework, installed before importing OXI_E16.

The package's __init__ imports the Live surface, so every test module that imports
anything from OXI_E16 needs this first.
"""

import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


# -- a fake ableton.v2 ---------------------------------------------------------

class FakeControlSurface(object):
    def __init__(self, c_instance, *a, **k):
        self._c_instance = c_instance

    def update_display(self):
        pass

    def disconnect(self):
        pass

    def build_midi_map(self, handle):
        pass

    def receive_midi(self, midi_bytes):
        raise AssertionError("base receive_midi must not be reached")

    def schedule_message(self, delay, callback):
        self._c_instance.scheduled.append(callback)

    def _send_midi(self, message):
        self._c_instance.sent.append(tuple(message))


def _install_fake_live():
    ableton = types.ModuleType("ableton")
    v2 = types.ModuleType("ableton.v2")
    cs = types.ModuleType("ableton.v2.control_surface")
    cs.ControlSurface = FakeControlSurface
    ableton.v2 = v2
    v2.control_surface = cs
    sys.modules.update({"ableton": ableton, "ableton.v2": v2,
                        "ableton.v2.control_surface": cs})


_install_fake_live()
