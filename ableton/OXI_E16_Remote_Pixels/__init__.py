"""OXI E16 in Remote Mode, with the screen drawn by the script. EXPERIMENTAL.

Same as OXI_E16_Remote, except that the display is pixels rather than the firmware's
labels layout: a 5-character name and value under every encoder, and a banner for the
touched parameter or the device. OXI_E16_Remote stays the stable choice.

The implementation lives in the sibling OXI_E16 package (remote_surface.py), so install
BOTH folders side by side in Live's Remote Scripts folder. Pick one of OXI_E16,
OXI_E16_Remote or OXI_E16_Remote_Pixels per port, never two on the same E16.
"""

from OXI_E16.remote_surface import OxiE16RemotePixels


def create_instance(c_instance):
    return OxiE16RemotePixels(c_instance)
