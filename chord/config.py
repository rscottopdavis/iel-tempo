"""Project paths. Source datasets are read-only inputs to the engine."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
POLICY_PATH = PROJECT_ROOT / "policies" / "commercial_policy.json"
EVAL_CASES_PATH = PROJECT_ROOT / "evals" / "cases.json"

DATA_FILES = ("markets.csv", "services.csv", "partners.csv", "rates.csv", "customers.csv")
