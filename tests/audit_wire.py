#!/usr/bin/env python3
"""Search every body the gateway forwarded upstream for the given private values. Prints counts, never bodies.
Usage: audit_wire.py USER VALUE [VALUE...]   (exit 1 if any value was found)"""
import json, sys
from pathlib import Path
user, values = sys.argv[1], sys.argv[2:]
wire = Path.home() / 'lockstock-data' / user / 'workspace' / 'ccproxy-wire'
files = sorted(wire.glob('*.json'))
hits = {v: 0 for v in values}
for f in files:
    text = f.read_text()
    text = text + json.dumps(json.loads(text), ensure_ascii=False)  # also catch \\u-escaped forms
    for v in values:
        if v.lower() in text.lower():
            hits[v] += 1
print(f'{len(files)} forwarded requests checked')
for v, n in hits.items():
    print(f'  {"LEAK" if n else "ok  "} {v!r}: in {n} requests')
sys.exit(1 if any(hits.values()) else 0)
