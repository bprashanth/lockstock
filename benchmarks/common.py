"""Shared setup for the bench: paths, and io's code and the gateway on sys.path."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IO_DESKTOP = Path(os.environ['IO_DESKTOP']).resolve() if os.environ.get('IO_DESKTOP') else ROOT
OUT = ROOT / 'benchmarks' / 'out'
GATEWAY = Path(os.environ.get('BENCH_GATEWAY', ROOT / 'gateway')).resolve()  # a frozen copy for baselines
for p in (str(IO_DESKTOP), str(GATEWAY), str(ROOT / 'benchmarks')):
    if p not in sys.path:
        sys.path.insert(0, p)
os.environ.setdefault('IDLI_SCANNER', 'https://privacy.idli.cc/scan')
