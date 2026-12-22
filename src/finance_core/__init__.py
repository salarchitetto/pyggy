"""Pure, UI-free personal finance calculations.

Rules for this package (enforced by import-linter and tests):
- no imports from Qt, storage, network or the ``pyggy`` app;
- money is always ``decimal.Decimal``, never ``float``.
"""

__version__ = "0.0.1"
