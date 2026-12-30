"""APEX: a multi-timeframe algorithmic trading engine."""

__version__ = "2.0.0"

import os as _os

# APEX works on many markets side by side, on a PC that also runs MetaTrader. Left alone, the maths libraries
# start one busy thread per processor core for each of those jobs, and the page then waits its turn.
for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    _os.environ.setdefault(_name, "1")
