"""Act as the person in a browser: add a whole folder (or several files) on their IO drop page, then review each
spreadsheet in turn and share it with the suggested choices.
Usage: drop_many.py USER FOLDER_OR_FILES... [--shots DIR] [--prefix NAME]   (a Python that has Playwright)
The drop link's secret is read from the person's workspace on this machine, as the person would get it from Claude.
Prints what the page said and how long each step took."""
import argparse
import json
import os
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument('user')
ap.add_argument('paths', nargs='+')
ap.add_argument('--shots', default=str(Path.home() / 'lockstock-data' / 'shots'))
ap.add_argument('--prefix', default='many')
a = ap.parse_args()
shots = Path(a.shots)
shot = lambda page, name, full=False: page.screenshot(path=str(shots / f'{a.prefix}-{name}.png'), full_page=full)
data = Path(os.environ.get('LOCKSTOCK_DATA', Path.home() / 'lockstock-data'))
base = os.environ.get('IO_URL', 'http://127.0.0.1:8871')
t = json.loads((data / a.user / 'workspace' / 'drop.json').read_text())['token']
folder = len(a.paths) == 1 and Path(a.paths[0]).is_dir()
with sync_playwright() as p:
    b = p.chromium.launch()
    page = b.new_page(viewport={'width': 1200, 'height': 860})
    page.on('dialog', lambda d: (print('confirm:', d.message.replace('\n', ' / ')), d.accept()))
    page.goto(f'{base}/drop/{a.user}?t={t}')
    shot(page, '1-drop')
    t0 = time.time()
    page.set_input_files('#d' if folder else '#f', a.paths[0] if folder else a.paths)
    page.wait_for_timeout(1500)
    shot(page, '2-working')
    page.wait_for_selector('#list', state='visible', timeout=900000)
    print(f'checked in {time.time() - t0:.0f}s:', ' | '.join(page.locator('#items li').all_inner_texts()))
    print('note:', page.inner_text('#msg'))
    shot(page, '3-summary')
    if page.is_visible('#review'):
        print('button:', page.inner_text('#review'))
        page.click('#review')
        i = 0
        while True:
            try:
                page.wait_for_selector('#grid table', timeout=8000)  # the next review opens by itself
            except Exception:
                break
            i += 1
            print('review:', page.inner_text('.file'))
            shot(page, f'4-review-{i}')
            page.click('button[value=approve]')
            page.wait_for_selector('.card.ok h1')
            page.wait_for_timeout(300)
            print('  then:', page.inner_text('h1'), '/', page.inner_text('p.dim'))
            shot(page, f'5-after-{i}')
    b.close()
