"""Open a person's newest IO mini at its public link in a browser, as they would; screenshot, print its text and
any page errors. Usage: open_mini.py USER SHOT.png [js-to-run-first]   (Python with Playwright)"""
import json, os, sys
from pathlib import Path
from playwright.sync_api import sync_playwright
user, shot = sys.argv[1], sys.argv[2]
base = os.environ.get('IO_URL', 'https://silo.idli.cc/lockstock')
minis = sorted((Path.home() / 'lockstock-data' / user / 'workspace' / 'minis').iterdir(), key=lambda p: p.stat().st_mtime)
m = minis[-1]; t = json.loads((m / 'mini.json').read_text())['token']
errs = []
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={'width': 1280, 'height': 1000})
    pg.on('console', lambda x: x.type == 'error' and errs.append(x.text))
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto(f'{base}/m/{user}/{m.name}/?t={t}'); pg.wait_for_timeout(4000)
    if len(sys.argv) > 3:
        pg.evaluate(sys.argv[3]); pg.wait_for_timeout(1500)
    pg.screenshot(path=shot, full_page=True)
    print('mini:', m.name, '| versions:', len(list(m.glob('v*.html'))), '| errors:', errs[:5])
    print(pg.inner_text('body')[:2500])
    b.close()
