"""How often the name column (first column) of each synthetic case is suggested for hiding, by heading kind."""
import collections
import json
import sys
import tempfile
from pathlib import Path

import common  # noqa: F401
import ioservice

cs = [json.loads(l) for l in open(sys.argv[1])]
tab = collections.defaultdict(lambda: [0, 0])
for c in cs:
    ws = ioservice.Workspace(tempfile.mkdtemp() + '/ws')
    ds = ws.add(Path(c['path']).name, Path(c['path']).read_bytes())
    r = next(iter(ws.suggestions(ds).values()))[0]
    for key in (c['axes']['heading'], 'all'):
        tab[key][0] += 1
        tab[key][1] += bool(r['mask'])
print({k: f'{m}/{n} ({m / n:.0%})' for k, (n, m) in sorted(tab.items())})
