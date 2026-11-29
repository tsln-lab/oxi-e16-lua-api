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


class Banks(unittest.TestCase):
    """parameter_banks against a table of our own."""

    def setUp(self):
        self.saved = oxi_e16.BANK_DEFINITIONS
        oxi_e16.BANK_DEFINITIONS = {}

    def tearDown(self):
        oxi_e16.BANK_DEFINITIONS = self.saved

    def layout(self, device):
        """Each bank as (name, [parameter name or None, ...])."""
        return [(name, [None if e is None else e[0].name for e in entries])
                for name, entries in oxi_e16.parameter_banks(device)]

    def shown(self, device):
        return [None if e is None else e[1]
                for _name, entries in oxi_e16.parameter_banks(device)
                for e in entries]

    def test_no_table_chunks_raw_order_into_padded_banks(self):
        device = device_with([Param("Device On")] + [Param(c) for c in "ABCDEFGHI"])
        banks = self.layout(device)
        self.assertEqual(len(banks), 2)
        self.assertEqual(banks[0][1], list("ABCDEFGH"))
        self.assertEqual(banks[1][1], ["I"] + [None] * 7,
                         "a short bank pads rather than borrowing from the next")

    def test_padding_keeps_later_parameters_in_place(self):
        # The gap must stay a gap: closing it slides B onto the encoder A vacated.
        device = device_with([Param("Device On"), Param("A"), Param("B")])
        oxi_e16.BANK_DEFINITIONS = {
            "Thing": {"Main": bank("A", "Nothing Here", "B")}}
        self.assertEqual(self.layout(device)[0][1],
                         ["A", None, "B"] + [None] * 5)

    def test_a_parameter_may_appear_in_two_banks(self):
        # Push shows filter frequency in both its main and its filter bank. Removing the
        # second would leave a hole where Push has a control.
        device = device_with([Param("Device On"), Param("Freq"), Param("Res")])
        oxi_e16.BANK_DEFINITIONS = {
            "Thing": {"Main": bank("Freq"), "Filter": bank("Freq", "Res")}}
        banks = self.layout(device)
        self.assertEqual(banks[0][1][0], "Freq")
        self.assertEqual(banks[1][1][:2], ["Freq", "Res"])

    def test_unmentioned_parameters_get_their_own_bank(self):
        device = device_with([Param("Device On"), Param("A"), Param("Spare")])
        oxi_e16.BANK_DEFINITIONS = {"Thing": {"Main": bank("A")}}
        banks = self.layout(device)
        self.assertEqual(banks[0][0], "Main")
        self.assertEqual(banks[1][1][0], "Spare")

    def test_a_bank_of_nothing_is_dropped(self):
        device = device_with([Param("Device On"), Param("A")])
        oxi_e16.BANK_DEFINITIONS = {
            "Thing": {"Main": bank("A"), "Absent": bank("Nope", "Neither")}}
        self.assertEqual([name for name, _ in self.layout(device)], ["Main"])

    def test_slot_objects_fill_a_bank(self):
        device = device_with([Param("Device On"), Param("B"), Param("A")])
        oxi_e16.BANK_DEFINITIONS = {
            "Thing": {"Main": bank(SlotDescription("A"), SlotDescription("B"))}}
        self.assertEqual(self.layout(device)[0][1][:2], ["A", "B"])

    def test_a_conditional_slot_follows_the_device_state(self):
        mode = Param("Mode", value=0.0)
        mode.original_name = "Mode"
        device = device_with([Param("Device On"), mode, Param("Coarse"), Param("Fine")])
        slot = SlotDescription("Coarse", when=("Mode", 1.0, "Fine"))
        oxi_e16.BANK_DEFINITIONS = {"Thing": {"Main": bank(slot)}}

        self.assertEqual(self.layout(device)[0][1][0], "Coarse")
        mode.value = 1.0
        self.assertEqual(self.layout(device)[0][1][0], "Fine",
                         "the same slot should point elsewhere once the mode changes")

    def test_a_slot_can_rename_what_the_encoder_shows(self):
        device = device_with([Param("Device On"), Param("Frequency")])
        oxi_e16.BANK_DEFINITIONS = {
            "Thing": {"Main": bank(SlotDescription("Frequency", shown="Freq"))}}
        self.assertEqual(self.layout(device)[0][1][0], "Frequency")
        self.assertEqual(self.shown(device)[0], "Freq")

    def test_no_override_leaves_the_shown_name_alone(self):
        # None, not a copy of the parameter's name: the label is taken from the parameter
        # at bind time, so a copy would pin a snapshot of it.
        device = device_with([Param("Device On"), Param("A")])
        oxi_e16.BANK_DEFINITIONS = {"Thing": {"Main": bank("A")}}
        self.assertIsNone(self.shown(device)[0])

    def test_a_renamed_parameter_keeps_its_bank_position(self):
        # Mapping a rack macro renames it; the bank still refers to the original name.
        macro = Param("Cutoff")
        macro.original_name = "Macro 1"
        device = device_with([Param("Device On"), Param("Macro 2"), macro])
        oxi_e16.BANK_DEFINITIONS = {"Thing": {"Macros": bank("Macro 1", "Macro 2")}}
        self.assertEqual(self.layout(device)[0][1][:2], ["Cutoff", "Macro 2"])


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
