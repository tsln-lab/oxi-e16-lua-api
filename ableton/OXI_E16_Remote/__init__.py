"""OXI E16 in Remote Mode: Live drives the E16's screen and rings directly, no Lua script.

The implementation lives in the sibling OXI_E16 package (remote_surface.py), so install
BOTH folders side by side in Live's Remote Scripts folder. Live puts that folder on the
import path, which is what makes the absolute import below work.

Pick one of "OXI_E16", this entry, or "OXI_E16_Remote_Pixels" (the experimental pixel
display) in Live's Control Surface list, never two on the same port:
this one switches the E16 into Remote Mode, which the Lua version does not expect.
"""

from OXI_E16.remote_surface import OxiE16Remote


def create_instance(c_instance):
    return OxiE16Remote(c_instance)
