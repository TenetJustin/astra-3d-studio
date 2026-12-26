"""Build and inspect both city viewers in isolated Chromium. Requires starter npm ci and Playwright."""
from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT/'assets/starter/city-build.mjs'
ORIGIN = 'http://localhost/'


def build(folder):
    pack, single = folder/'park', folder/'offline.html'
    subprocess.run([sys.executable, ROOT/'scripts/city.py', 'build', ROOT/'assets/starter/site.json',
                    '--tile', '32', '--route', ROOT/'assets/city/park-route.json', '--landmark',
                    ROOT/'assets/city/loft.json', '--out', pack, '--strict'], check=True)
    for args in (['--out', single], ['--stream']):
        subprocess.run(['node', BUILDER, pack, *args], check=True)
    return pack, single


def inspect(browser, pack, single, plan, broken=False):
    streaming = single is None
    page = browser.new_page(offline=True, viewport=dict(width=720, height=680))
    page.set_default_timeout(15000)
    errors, requests = [], Counter()
    page.on('pageerror', lambda e: errors.append(str(e)))

    def console(msg):
        if msg.type == 'error' and not (broken and '分块校验失败' in msg.text):
            errors.append(msg.text)

    page.on('console', console)
    steps = plan['steps']
    files = {ORIGIN+'tiles/'+f.name: f for f in (pack/'tiles').glob('*.json')}
    damaged = steps[0]['visible'][0]['id']

    def local_only(route):
        url = route.request.url
        if streaming and url == ORIGIN+'index.html':
            route.fulfill(path=pack/'index.html', content_type='text/html; charset=utf-8')
        elif streaming and url in files:
            path = files[url]
            requests[path.stem] += 1
            raw = path.read_bytes()
            if broken and path.stem == damaged:
                raw += b' '  # Valid JSON with the wrong digest.
            route.fulfill(body=raw, content_type='application/json')
        else:
            errors.append('Unexpected request '+url)
            route.abort()

    page.route('**/*', local_only)
    if streaming:
        # Localhost gives the viewer a secure crypto.subtle context. No listening port or network.
        page.goto(ORIGIN+'index.html')
    else:
        page.set_content(single.read_text(encoding='utf8'))
    if broken:
        expect(page.locator('#load')).to_contain_text('分块校验失败 '+damaged, timeout=15000)
        assert page.locator('body').get_attribute('data-ready') != '1'
        assert not errors, errors
        page.close()
        return

    def verify_step(i):
        page.wait_for_selector(f'body[data-ready="1"][data-step="{i}"]')
        body = page.locator('body')
        step = steps[i]
        groups = step['visible'] + step['prefetch']
        assert int(body.get_attribute('data-resident')) == len(groups)
        assert 0 < int(body.get_attribute('data-bytes')) <= plan['memoryMiB'] * 1048576
        assert 0 < int(body.get_attribute('data-triangles')) <= plan['triangles']
        expect(page.locator('#seek')).to_have_value(str(i))
        expect(page.locator('#time')).to_contain_text(f"{step['time']:.2f} s")
        if i == 0:
            expected = {a['id'] for a in groups} if streaming else set()
            assert set(requests) == expected, requests
        return len(groups)

    first = verify_step(0)
    expect(page.locator('#name')).to_contain_text('滨水公园')
    page.click('#next')
    verify_step(1)
    page.click('#back')
    verify_step(0)
    near = max(range(len(steps)), key=lambda i: steps[i]['triangles'])
    page.locator('#seek').fill(str(near))
    verify_step(near)
    before = page.locator('#view').screenshot()
    page.click('#mode')
    verify_step(near)
    expect(page.locator('#mode')).to_have_text('恢复材质')
    assert page.locator('#view').screenshot() != before, 'LOD palette did not change the rendered pixels'
    page.click('#mode')
    verify_step(near)
    expect(page.locator('#mode')).to_have_text('细节分级')
    page.locator('#seek').press('End')
    final = verify_step(len(steps)-1)
    assert final < first, 'Stale tile/LOD groups were retained'
    for w, h in ((320,640), (1280,720)):
        page.set_viewport_size(dict(width=w, height=h))
        for selector in ['nav', '#view', '#mode', '#seek']:
            box = page.locator(selector).bounding_box()
            assert box['width'] > 0 and box['x'] >= 0 and box['x']+box['width'] <= w+.5, box
    assert not errors, errors
    page.close()
    print('PASS', 'streaming' if streaming else 'offline', f'{first} → {final} resident groups, controls, LOD and layout')


def test_city():
    with tempfile.TemporaryDirectory() as name, sync_playwright() as pw:
        folder = Path(name)
        pack, single = build(folder)
        plan = json.loads((pack/'plan.json').read_text(encoding='utf8'))
        browser = pw.chromium.launch(executable_path=shutil.which('chromium'), headless=True,
                                     args=['--enable-unsafe-swiftshader'])
        inspect(browser, pack, single, plan)
        inspect(browser, pack, None, plan)
        inspect(browser, pack, None, plan, broken=True)
        browser.close()
        # The offline bundler must also reject a changed file rather than bake it into a preview.
        tile = pack/'tiles'/(plan['steps'][0]['visible'][0]['id']+'.json')
        tile.write_bytes(tile.read_bytes()+b' ')
        target = folder/'invalid.html'
        result = subprocess.run(['node', BUILDER, pack, '--out', target], text=True, capture_output=True)
        assert result.returncode != 0 and 'Changed tiles/' in result.stderr and not target.exists()
        print('PASS changed tiles refused by streaming viewer and offline build')


if __name__ == '__main__':
    test_city()
