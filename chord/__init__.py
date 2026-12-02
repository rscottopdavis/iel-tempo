"""Chord — deterministic commercial decision engine for Common Chord Global (synthetic data).

Business logic lives in this package and has no dependency on the user interface
or on any AI provider. Public entry points:

    from chord.data_loader import load_dataset
    from chord.policy import load_policy
    from chord.engine import evaluate_opportunity
"""

__version__ = "0.1.0"
ENGINE_VERSION = f"chord-engine/{__version__}"
