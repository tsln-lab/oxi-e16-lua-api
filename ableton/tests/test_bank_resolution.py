"""How a curated bank definition is turned into an ordered list of parameters.

    python3 -m unittest discover -s ableton/tests

The bank tables themselves are imported from the running Live, so none of them exist here.
Everything below is invented: a small table of our own, and a stand-in for the slot
objects Push's table is built from, written to the contract the decompiled scripts show
(`ableton/v2/control_surface/parameter_slot_description.py`) — resolves only once bound to
a device, and may override the displayed name.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_live import FakeControlSurface  # noqa: E402,F401  (installs the fake)
from test_remote_surface import Obj, Param  # noqa: E402
from OXI_E16 import oxi_e16  # noqa: E402


class SlotDescription(object):
    """A bank slot that is not a plain string.

    Mirrors the real contract in two ways that matter: `str()` raises until
    `set_parameter_host` has computed the content, and the slot may carry a
    `display_name_transformer` that renames what the encoder shows.
    """

    def __init__(self, default, when=None, shown=None):
        self._default = default
        self._when = when          # (condition name, value it must have, name to use)
        self._shown = shown
        self._content = None
        self.display_name_transformer = None
        self.hosts = []

    def set_parameter_host(self, device):
        self.hosts.append(device)
        name = self._default
        if self._when is not None and device is not None:
            wanted_name, wanted_value, instead = self._when
            for param in device.parameters:
                if param.original_name == wanted_name and param.value == wanted_value:
                    name = instead
                    break
        self._content = name
        if self._shown is not None:
            self.display_name_transformer = lambda _own: self._shown

    def __str__(self):
        if self._content is None:
            # What the real one does: its cached content is None until it is bound, and
            # __str__ returning None is a TypeError.
            raise TypeError("__str__ returned non-string (NoneType)")
        return self._content


def device_with(params, class_name="Thing"):
    return Obj(name="Thing", class_name=class_name, parameters=params)


def bank(*slots):
    return {oxi_e16.BANK_PARAMETERS_KEY: slots}


class Resolution(unittest.TestCase):
    """resolve_slot on its own."""

    def test_plain_string_passes_through(self):
        # The generic defaults table is all strings; it must keep working.
        self.assertEqual(oxi_e16.resolve_slot("Cutoff", None), ("Cutoff", None))

    def test_empty_string_is_no_slot(self):
        # Banks pad to eight with empty entries.
        self.assertEqual(oxi_e16.resolve_slot("", None), (None, None))

    def test_slot_object_is_bound_before_reading(self):
        slot = SlotDescription("Cutoff")
        device = device_with([Param("Cutoff")])
        name, _ = oxi_e16.resolve_slot(slot, device)
        self.assertEqual(name, "Cutoff")
        self.assertEqual(slot.hosts, [device], "the slot must be bound to the device")

    def test_unresolvable_slot_is_skipped_not_raised(self):
        class Stubborn(object):
            def __str__(self):
                raise TypeError("__str__ returned non-string (NoneType)")

        self.assertEqual(oxi_e16.resolve_slot(Stubborn(), None), (None, None))

    def test_anything_else_is_skipped(self):
        self.assertEqual(oxi_e16.resolve_slot(object(), None), (None, None))


class Ordering(unittest.TestCase):
    """ordered_parameters against a table of our own."""

    def setUp(self):
        self.saved = oxi_e16.BANK_DEFINITIONS
        oxi_e16.BANK_DEFINITIONS = {}

    def tearDown(self):
        oxi_e16.BANK_DEFINITIONS = self.saved

    def names(self, device):
        return [(p.name, shown) for p, shown in oxi_e16.ordered_parameters(device)]

    def test_no_table_keeps_raw_order_without_the_on_switch(self):
        device = device_with([Param("Device On"), Param("A"), Param("B")])
        self.assertEqual(self.names(device), [("A", None), ("B", None)])

    def test_curated_order_wins_and_leftovers_follow(self):
        device = device_with([Param("Device On"), Param("Spare"), Param("B"), Param("A")])
        oxi_e16.BANK_DEFINITIONS = {"Thing": {"Main": bank("A", "", "B")}}
        self.assertEqual(self.names(device),
                         [("A", None), ("B", None), ("Spare", None)])

    def test_slot_objects_order_the_page(self):
        device = device_with([Param("Device On"), Param("B"), Param("A")])
        oxi_e16.BANK_DEFINITIONS = {
            "Thing": {"Main": bank(SlotDescription("A"), SlotDescription("B"))}}
        self.assertEqual([n for n, _ in self.names(device)], ["A", "B"])

    def test_a_conditional_slot_follows_the_device_state(self):
        mode = Param("Mode", value=0.0)
        mode.original_name = "Mode"
        device = device_with([Param("Device On"), mode, Param("Coarse"), Param("Fine")])
        slot = SlotDescription("Coarse", when=("Mode", 1.0, "Fine"))
        oxi_e16.BANK_DEFINITIONS = {"Thing": {"Main": bank(slot)}}

        self.assertEqual([n for n, _ in self.names(device)][0], "Coarse")
        mode.value = 1.0
        self.assertEqual([n for n, _ in self.names(device)][0], "Fine",
                         "the same slot should point elsewhere once the mode changes")

    def test_a_slot_can_rename_what_the_encoder_shows(self):
        device = device_with([Param("Device On"), Param("Frequency")])
        oxi_e16.BANK_DEFINITIONS = {
            "Thing": {"Main": bank(SlotDescription("Frequency", shown="Freq"))}}
        self.assertEqual(self.names(device), [("Frequency", "Freq")])

    def test_a_renamed_parameter_keeps_its_bank_position(self):
        # Mapping a rack macro renames it; the bank still refers to the original name.
        macro = Param("Cutoff")
        macro.original_name = "Macro 1"
        device = device_with([Param("Device On"), Param("Macro 2"), macro])
        oxi_e16.BANK_DEFINITIONS = {"Thing": {"Macros": bank("Macro 1", "Macro 2")}}
        self.assertEqual([n for n, _ in self.names(device)], ["Cutoff", "Macro 2"])


class Labels(unittest.TestCase):
    """What the override does to the four characters and the full name."""

    def test_display_name_override_reaches_the_label(self):
        param = Param("Frequency")
        self.assertEqual(oxi_e16.display_name(param, None), "Frequency")
        self.assertEqual(oxi_e16.display_name(param, lambda own: "Freq"), "Freq")

    def test_a_failing_transformer_falls_back_to_the_parameter(self):
        def explode(_own):
            raise ValueError("no")

        self.assertEqual(oxi_e16.display_name(Param("Frequency"), explode), "Frequency")

    def test_an_empty_override_falls_back_to_the_parameter(self):
        self.assertEqual(oxi_e16.display_name(Param("Frequency"), lambda own: ""),
                         "Frequency")


class Source(unittest.TestCase):
    def test_a_source_is_always_named(self):
        # Outside Live neither table imports, which is itself a reportable state.
        self.assertIn(oxi_e16.BANK_SOURCE, ("Push 2", "Live defaults", "none"))


if __name__ == "__main__":
    unittest.main()
