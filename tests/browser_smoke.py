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
    expect(page.locator("#bezel_openings")).to_have_value("right")
    expect(page.locator("#tabletBase")).to_be_visible()
    editor = page.locator("#editorCanvas").bounding_box()
    device = page.locator("#tabletBase").bounding_box()
    assert abs(editor["width"] / device["width"] - 207.82 / 250.6) < .001
    page.uncheck("#showDevice")
    expect(page.locator("#tabletBase")).to_be_hidden()
    page.check("#showDevice")
    page.check("#mask")
    page.fill("#corner_guard_mm", "11")
    page.click("#zoomBtn")
    expect(page.locator("#zoomBtn")).to_have_attribute("aria-pressed", "true")
    page.keyboard.press("Escape")
    with page.expect_download() as saved, page.expect_response("**/api/template") as response:
        page.click("#templateBtn")
    payload = response.value.request.post_data_json
    assert payload["corner_guard_mm"] == 11
    assert payload["bezel_openings"] == "right" and payload["home_inset_mm"] == 10.7
    assert payload["bezel_diameter_mm"] == 15
    content = saved.value.path().read_text()
    assert content.count('class="opening"') == 22  # Includes the physical Home button outside the screenshot.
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
    expect(page.locator("#holeCount")).to_have_text("13 個孔")
    expect(page.locator("#modelCanvas")).to_be_visible()
    page.locator("#slideRange").fill("50")
    expect(page.locator("#slidePosition")).to_have_text("提起 50%")
    page.click("#quickFields summary")
    page.fill("#pad_inset_mm", "6")
    with page.expect_download() as saved:
        page.click("#cornerBtn")
    assert saved.value.suggested_filename == "aac-trial-corner.stl"
    page.click("#quickFields summary")
    check_rack(page)
    for angle in ["frontView", "sideView", "backView", "resetView"]:
        page.click("#" + angle)
    expect(page.locator("#slidePosition")).to_have_text("已套合")
    page.click("#rotate")
    expect(page.locator("#bezel_openings")).to_have_value("bottom")
    page.click("#rotate")
    expect(page.locator("#bezel_openings")).to_have_value("right")
    page.fill("#bed_margin_mm", "2")
    expect(download).to_contain_text("2 片")
    page.fill("#bed_margin_mm", "0")
    page.select_option("#printer", "a1-mini")
    page.click('[data-mount="clips"]')
    expect(download).to_contain_text("2 片")
    page.locator("#slideRange").fill("50")
    expect(page.locator("#slidePosition")).to_have_text("滑出 50%")
    page.click('[data-mount="quick"]')
    for model, count in [("ipad-10", 4), ("air-13", 4)]:
        page.select_option("#presetSelect", model)
        expect(page.locator("#bezel_openings")).to_have_value("none")
        assert page.locator("#bezel_openings option[value=right]").evaluate("o => o.disabled")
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
    page.click("#rotate")
    expect(download).to_be_disabled()
    expect(page.locator("#templateBtn")).to_be_disabled()
    page.click("#rotate")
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


def check_rack(page):
    page.click("#rackBtn")
    expect(page.locator("#rackCaption")).to_contain_text("目前版面")
    expect(page.locator("#rackDimensions")).to_contain_text("144 × 164 × 82 mm")
    expect(page.locator("#rackSpace")).to_contain_text("26.5 公分")
    page.locator("#rackCount").fill("0")
    expect(page.locator("#rackCaption")).to_have_text("空架")
    page.locator("#rackCount").fill("6")
    expect(page.locator("#rackShown")).to_have_text("6 片")
    page.click("#rackLift")
    expect(page.locator("#rackLift")).to_have_text("放回第 3 片")
    expect(page.locator("#rackCaption")).to_have_text("向上提 6 公分")
    page.click("#rackLift")
    page.select_option("#rackSlots", "9")
    expect(page.locator("#rackDimensions")).to_contain_text("144 × 239 × 82 mm")
    page.select_option("#rackPrinter", "a1-mini")
    expect(page.locator("#rackSlots")).to_have_value("6")
    assert page.locator("#rackSlots option[value='9']").evaluate("option => option.disabled")
    page.select_option("#rackSlots", "4")
    page.fill("#rackThickness", "5")
    expect(page.locator("#rackAlert")).to_contain_text("板厚")
    expect(page.locator("#rackCount")).to_be_disabled()
    page.fill("#rackThickness", "")
    expect(page.locator("#rackDownload")).to_be_disabled()
    page.fill("#rackThickness", "3")
    expect(page.locator("#rackDimensions")).to_contain_text("144 × 114 × 82 mm")
    expect(page.locator("#rackAlert")).to_be_hidden()
    for button, name in [("rackGauge", "aac-rack-test-4mm.stl"),
                         ("rackDownload", "aac-rack-4-slot-4mm.stl")]:
        with page.expect_download() as saved:
            page.click("#"+button)
        assert saved.value.suggested_filename == name
        stl = saved.value.path().read_bytes()
        assert len(stl) == 84 + 50 * int.from_bytes(stl[80:84], "little")
    with page.expect_popup() as popup:
        page.click("#rackLabels")
    labels = popup.value
    expect(labels.locator(".decal.board")).to_have_count(4)
    labels.fill("#prefix", "b")
    labels.locator("#names input").first.fill("清潔用品")
    expect(labels.locator(".decal.board").first).to_have_text("B1")
    expect(labels.locator(".decal.rack").first).to_have_text("清潔用品")
    labels.close()
    page.click("#rackClose")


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
        browser = playwright.chromium.launch(executable_path=which("chromium"), args=["--enable-unsafe-swiftshader"])
        tab = browser.new_page()
        errors = []
        tab.on("pageerror", lambda error: errors.append(str(error)))
        check(tab)
        assert not errors, errors
        browser.close()
        print("Browser checks passed")
