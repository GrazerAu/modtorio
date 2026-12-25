"""Socket dimensions for connection validation without loading sprite pixels or NumPy."""

# A tube is 9 px across at 64 px per tile, as vanilla's; each tube's axis stands HALF_GAP from its
# run's centre line, in world units across the run. Across the screen the pair is 6.96 px apart,
# a tile over the ground squash deep, and up it 9 px.
RADIUS = 0.0703125
PX = 64                                   # vanilla's sprite pixels per tile

# A heat socket at a connection (`forge.bl.heat_pipe.socket`, from the contact chamber's pass 15):
# the tubes reach TUBE_IN into a gland and run TUBE_OUT past the edge before the view cut; two nut
# rings, RING_R round each tube and RING_T thick, have their outer face RING_IN inside the edge;
# the gland behind them is GLAND_W across, GLAND_DEPTH deep and GLAND_RISE above the tubes, with
# BOLTS on its face.
UP_PX = 0.5                               # K4: a side socket's axis draws 0.5 px above its row's centre
RING_IN, RING_T, RING_R = 0.012, 0.036, RADIUS + 0.02
TUBE_IN, TUBE_OUT = 0.03, 0.3
GLAND_W, GLAND_DEPTH, GLAND_RISE = 0.42, 0.26, 0.09
BOLTS, BOLT_R = (-0.165, 0.0, 0.165), 0.019
HEATED_TINT = (0.5, 0.4, 0.3, 0.5)        # vanilla's heated heat pipe tint; a draw_as_light copy beside it


def gland_top(z: float) -> float:
    """The gland's top for tubes whose axis stands at height `z`."""
    return z + RADIUS + GLAND_RISE
