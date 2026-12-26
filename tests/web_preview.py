"""Optional offline WebGL smoke test after npm ci in both assets folders and starter build."""
import json
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from playwright.sync_api import sync_playwright, expect


ROOT = Path(__file__).resolve().parents[1]


def fixture(path):
    """Create a triangle with a morph target and two translation clips, in glTF 2.0."""
    doc = {"asset": {"version": "2.0"}, "bufferViews": [], "accessors": [],
           "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "Test"}], "animations": []}
    data = bytearray()

    def accessor(rows):
        width = len(rows[0])
        raw = b''.join(struct.pack('<' + 'f'*width, *row) for row in rows)
        i = len(doc["bufferViews"])
        doc["bufferViews"].append(dict(buffer=0, byteOffset=len(data), byteLength=len(raw)))
        data.extend(raw)
        doc["accessors"].append(dict(bufferView=i, componentType=5126, count=len(rows),
                                     type="SCALAR" if width == 1 else "VEC3",
                                     min=list(map(min, zip(*rows))), max=list(map(max, zip(*rows)))))
        return i

    base = accessor([(-1,-1,0), (1,-1,0), (0,1,0)])
    morph = accessor([(0,0,0), (0,0,0), (0.25,0,0)])
    doc["meshes"] = [dict(primitives=[dict(attributes={"POSITION": base},
                                           targets=[{"POSITION": morph}])],
                          weights=[0.1], extras=dict(targetNames=["Smile"]))]
    for n, name in enumerate(["Idle", "Leap"], start=1):
        times = accessor([(0,), (n,)])
        values = accessor([(0,0,0), (0,n/4,0)])
        doc["animations"].append(dict(name=name, samplers=[dict(input=times, output=values)],
                                      channels=[dict(sampler=0, target=dict(node=0, path="translation"))]))
    doc["buffers"] = [dict(byteLength=len(data))]
    raw = json.dumps(doc).encode()
    raw += b' ' * (-len(raw) % 4)
    path.write_bytes(struct.pack("<4sIIII", b'glTF', 2, len(data)+len(raw)+28, len(raw), 0x4e4f534a)
                     + raw + struct.pack("<I4s", len(data), b'BIN\0') + data)


def test_pages():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        folder = Path(folder)
        fixture(folder / 'test.glb')
        viewer = folder / 'viewer.html'
        subprocess.run(['node', 'build.mjs', folder / 'test.glb', viewer, 'Test'],
                       cwd=ROOT / "assets/viewer", check=True)
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"), headless=True,
                                     args=['--enable-unsafe-swiftshader'])
        page = browser.new_page(offline=True, viewport={"width": 390, "height": 844})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: errors.append(r.url) if r.url.startswith("http") else None)
        page.set_default_timeout(12000)
        page.set_content(viewer.read_text(encoding="utf-8"))
        page.wait_for_selector('body[data-ready="1"]')
        expect(page.locator("#clip option")).to_have_count(2)
        page.select_option("#clip", label="Leap")
        page.locator("#seek").press("Home")
        page.locator("#seek").press("End")
        expect(page.locator("#time")).to_have_text("2.00 s")
        page.click("#play")
        expect(page.locator("#play")).to_have_text("暂停动画")
        page.locator("#weight").press("End")
        expect(page.locator("#percent")).to_have_text("100%")
        expect(page.locator("#play")).to_have_text("播放动画")
        page.click("#rotate")
        expect(page.locator("#rotate")).to_have_text("停止旋转")
        page.click("#reset")
        for size in [(320,640), (1280,720)]:
            page.set_viewport_size(dict(zip(("width", "height"), size)))
            box = page.locator('nav').bounding_box()
            assert box['x'] >= 0 and box['x'] + box['width'] <= size[0], box
        page.goto("about:blank")
        page.set_content((ROOT / "assets/starter/index.html").read_text(encoding="utf-8"))
        page.wait_for_selector('body[data-ready="1"]')
        page.select_option("#pick", value="court")
        expect(page.locator('#name')).to_have_text("庭院展馆")
        page.click("#top")
        page.click("#reset")
        browser.close()
        assert not errors, errors
        print("PASS offline viewer clips, seek, morph, play, rotate, layout and starter controls")


if __name__ == "__main__":
    test_pages()
