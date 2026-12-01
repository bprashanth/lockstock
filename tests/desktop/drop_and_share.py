"""Act as the person in a browser: open their IO drop link, choose a file, review, share with the defaults.
Usage: drop_and_share.py USER FILE [SHOTS_DIR]   (run with a Python that has Playwright)
The drop link's secret is read from the person's workspace on this machine, as the person would get it from Claude."""
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

user, f = sys.argv[1], sys.argv[2]
shots = Path(sys.argv[3] if len(sys.argv) > 3 else Path.home() / 'lockstock-data' / 'shots')
data = Path(os.environ.get('LOCKSTOCK_DATA', Path.home() / 'lockstock-data'))
base = os.environ.get('IO_URL', 'http://127.0.0.1:8871')
t = json.loads((data / user / 'workspace' / 'drop.json').read_text())['token']
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={'width': 1200, 'height': 900})
    page.goto(f'{base}/drop/{user}?t={t}')
    page.screenshot(path=str(shots / 'drop-1-page.png'))
    page.set_input_files('#f', f)
    page.wait_for_timeout(2500)
    page.screenshot(path=str(shots / 'drop-1b-progress.png'))  # upload / privacy-check progress
    page.wait_for_url('**/consent/**', timeout=600000)
    page.wait_for_selector('#grid table')
    page.screenshot(path=str(shots / 'drop-2-review.png'), full_page=True)
    page.click('button[value=approve]')
    page.wait_for_load_state()
    page.screenshot(path=str(shots / 'drop-3-shared.png'))
    print(page.inner_text('h1'))
    b.close()
