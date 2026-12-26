"""Optional Playwright check. Run against a local instance with a synthetic AAC screenshot."""
from shutil import which
from sys import argv
from zipfile import ZipFile

from playwright.sync_api import sync_playwright, expect


def check(page):
    page.goto(argv[1] if len(argv) > 1 else "http://127.0.0.1:10000")
    download = page.locator("#stlBtn")
    expect(download).to_be_disabled()
    expect(page.locator("#uploadBtn")).to_be_visible()
    with page.expect_file_chooser() as chooser:
        page.click("#uploadBtn")
    chooser.value.set_files({
        "name": "aac.png", "mimeType": "image/png", "buffer": sample_grid(page, toolbar=True),
    })
    expect(page.locator("#holeCount")).to_have_text("21 個孔")
    expect(page.locator("#toolbarSelect")).to_have_value("long")
    page.select_option("#toolbarSelect", "none")
    expect(page.locator("#holeCount")).to_have_text("20 個孔")
    page.click("#undoBtn")
    expect(page.locator("#holeCount")).to_have_text("21 個孔")
    page.check("#mask")
    page.fill("#corner_guard_mm", "11")
    page.click("#zoomBtn")
    expect(page.locator("#zoomBtn")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    with page.expect_download() as saved, page.expect_response("**/api/template") as response:
        page.click("#templateBtn")
    assert response.value.request.post_data_json["corner_guard_mm"] == 11
    content = saved.value.path().read_text()
    assert content.count('class="opening"') == 21
    assert 'id="ruler"' in content
    page.set_input_files("#imageInput", {
        "name": "blank.png", "mimeType": "image/png", "buffer": sample_grid(page, blank=True),
    })
    expect(page.locator("#status")).to_contain_text("未找到按鈕")
    expect(download).to_be_disabled()
    expect(page.locator("#templateBtn")).to_be_disabled()
    page.reload()
    page.click("#sampleBtn")
    expect(download).to_be_enabled()
    expect(page.locator("#fit")).to_have_text("可整片列印")
    page.fill("#bed_margin_mm", "2")
    expect(download).to_contain_text("2 片")
    page.fill("#bed_margin_mm", "0")
    page.select_option("#printer", "a1-mini")
    for model, count in [("ipad-10", 2), ("air-13", 4)]:
        page.select_option("#presetSelect", model)
        expect(download).to_be_enabled()
        expect(download).to_contain_text(f"{count} 片")
        with page.expect_download() as saved:
            download.click()
        with ZipFile(saved.value.path()) as archive:
            assert len(archive.namelist()) == count
            assert archive.testzip() is None

    # Separate decoding the screenshot from the detector reply to exercise races.
    page.click('[data-mount="none"]')
    routes = []
    page.route("**/api/detect", lambda route: routes.append(route))
    page.set_input_files("#imageInput", {
        "name": "grid.png", "mimeType": "image/png", "buffer": sample_grid(page),
    })
    expect(page.locator("#autoDetectBtn")).to_be_disabled()
    page.fill("#body_thickness_mm", "3.5")
    for button in ["gridBtn", "undoBtn", "svgBtn", "stlBtn"]:
        expect(page.locator("#" + button)).to_be_disabled()
    routes.pop().continue_()
    expect(page.locator("#holeCount")).to_have_text("20 個孔")
    expect(download).to_be_enabled()
    selected_width = page.input_value("#holeWidthInput")
    assert selected_width
    original = page.input_value("#width_mm")
    page.fill("#width_mm", "")
    expect(page.locator("#largerBtn")).to_be_disabled()
    page.fill("#width_mm", original)
    expect(page.locator("#holeWidthInput")).to_have_value(selected_width)
    expect(download).to_be_enabled()
    for width, height in [(390, 844), (844, 390), (1024, 768)]:
        page.set_viewport_size({"width": width, "height": height})
        assert page.locator(".canvas-panel").evaluate(
            "el => el.scrollHeight <= el.clientHeight && el.offsetWidth <= innerWidth"
        )
        assert page.locator("#canvasWrap").bounding_box()["height"] >= 295


def sample_grid(page, toolbar=False, blank=False):
    # Use a detached canvas for a full-resolution, synthetic screenshot.
    from base64 import b64decode

    url = page.evaluate("""([toolbar, blank]) => {
        const c = document.createElement('canvas');
        c.width = 1000; c.height = toolbar ? 960 : 800;
        const ctx = c.getContext('2d');
        ctx.fillStyle = 'white'; ctx.fillRect(0, 0, c.width, c.height);
        if (blank) return c.toDataURL();
        ctx.lineWidth = 4;
        if (toolbar) {
            ctx.strokeRect(5, 25, 990, 110);
            ctx.translate(0,160);
        }
        for (let x=10; x<1000; x+=200)
            for (let y=10; y<800; y+=200) ctx.strokeRect(x, y, 180, 180);
        return c.toDataURL();
    }""", [toolbar, blank])
    return b64decode(url.split(",")[1])


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=which("chromium"))
        tab = browser.new_page()
        errors = []
        tab.on("pageerror", lambda error: errors.append(str(error)))
        check(tab)
        assert not errors, errors
        browser.close()
        print("Browser checks passed")
