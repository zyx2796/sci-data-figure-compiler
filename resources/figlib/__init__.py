"""Deterministic, source-bound scientific chart compiler.

The package keeps its imports free of third-party libraries at import time:
matplotlib / Pillow / fontTools are imported only by the modules that emit or
inspect files, so the reader, the data model and the validator still work in a
minimal interpreter.
"""

__version__ = "1.0.0"
