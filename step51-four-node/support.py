import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OLD37 = ROOT.parent
METHODS = list(csv.DictReader((ROOT/'METHOD_MATRIX.csv').open()))
