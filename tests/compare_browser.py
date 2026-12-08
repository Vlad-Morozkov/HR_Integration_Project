"""Compare two local Streamlit runs using equivalent disposable SQLite fixtures."""
import argparse
import io
import os
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageChops
from playwright.sync_api import expect, sync_playwright
import requests


def loopback(url):
    address = urlsplit(url)
    return address.scheme in {"http", "ws"} and address.hostname in {"127.0.0.1", "localhost", "::1"}


def matches(a, b):
    diff = ImageChops.difference(a, b)
    bbox = diff.getbbox()
    if not bbox:
        return True
    # Chromium can differ by one RGB level on a few antialiased edge pixels.
    cropped = diff.crop(bbox)
    max_delta = max(high for _, high in cropped.getextrema())
    channels = cropped.split()
    visible_diff = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
    changed = cropped.width * cropped.height - visible_diff.histogram()[0]
    return max_delta <= 1 and changed <= 32


def exercise(engine, ui, api, output, side):
    # Both servers must be explicitly configured with separate disposable databases.
    assert loopback(ui) and loopback(api), "Only local fixtures are supported"
    client = requests.Session()
    client.trust_env = False
    client.headers["X-API-Key"] = os.environ["INTERNAL_API_KEY"]
    seed = client.post(api + "/api/initialize-demo", timeout=10)
    seed.raise_for_status()
    assert seed.json().get("positions_created") == 3, "Use a fresh fixture database"

    browser = engine.chromium.launch(
        executable_path=os.getenv("HR_CHROMIUM"),
        args=["--single-process", "--no-zygote"] if os.getenv("HR_CHROMIUM") else [],
    )
    page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="en-US", timezone_id="UTC")
    page.set_default_timeout(7000)
    page.route("**/*", lambda route: route.continue_() if loopback(route.request.url) else route.abort())
    snapshots = {}

    def screenshot(label):
        expect(page.get_by_test_id("stException")).to_have_count(0)
        page.evaluate("document.fonts.ready.then(() => null)")
        page.get_by_test_id("stMain").evaluate("(el) => { el.scrollTop = 0; }")
        # Move off controls after clicks to avoid capturing browser hover differences.
        page.mouse.move(0, 0)
        previous = None
        for _ in range(10):
            page.wait_for_timeout(175)
            buf = page.screenshot(full_page=True, animations="disabled")
            current = Image.open(io.BytesIO(buf)).convert("RGB")
            if previous is not None and current.size == previous.size and matches(current, previous):
                break
            previous = current
        else:
            raise AssertionError(f"{label}: screenshot did not settle")
        (output / f"{side}-{label}.png").write_bytes(buf)
        snapshots[label] = current

    page.goto(ui)
    submit = page.get_by_role("button", name="Submit Application", exact=True)
    expect(submit).to_be_visible(timeout=20000)
    candidate = page.get_by_test_id("stMain").inner_text()
    order = ("Fill with test data", "Clear fields", "Position", "Full Name", "Email",
             "Education", "Experience", "Birth Date", "Submit Application", "My Bookings")
    assert [candidate.index(x) for x in order] == sorted(candidate.index(x) for x in order)
    screenshot("candidate")

    # Compare HR with the same demo records on both builds, before creating a new record.
    mode = page.get_by_test_id("stRadio")
    mode.get_by_text("HR", exact=True).click()
    expect(page.get_by_role("button", name="Reset & Load Demo Data", exact=True)).to_be_visible()
    screenshot("recruiter")
    calendar = page.get_by_role("button", name="Expand calendar", exact=False)
    if calendar.count() != 1:
        calendar = page.get_by_role("button", name="Show calendar", exact=False)
    expect(calendar).to_have_count(1)
    calendar.click()
    expect(page.locator("iframe[title*='streamlit_calendar']")).to_be_visible(timeout=10000)
    screenshot("calendar")

    mode.get_by_text("About Project", exact=True).click()
    expect(page.get_by_role("heading", name="Key features and integrations")).to_be_visible()
    expect(page.get_by_text("Developed as a portfolio project", exact=False)).to_be_visible()
    expect(page.get_by_role("button", name="Reset & Load Demo Data", exact=True)).to_have_count(0)
    screenshot("about")
    page.reload()
    expect(submit).to_be_visible()

    fill = page.get_by_role("button", name="Fill with test data", exact=True)
    clear = page.get_by_role("button", name="Clear fields", exact=True)
    name = page.get_by_role("textbox", name="Full Name", exact=True)
    email = page.get_by_role("textbox", name="Email", exact=True)
    fill.click()
    expect(name).not_to_have_value("")
    clear.click()
    expect(name).to_have_value("")
    fill.click()
    expect(name).not_to_have_value("")
    email.fill("visual-regression@example.test")
    email.press("Tab")
    expect(email).to_have_value("visual-regression@example.test")
    expected_birth_date = page.locator("input[type=date]").input_value()
    submit.click()
    expect(page.get_by_text("Data submitted successfully.", exact=True)).to_be_visible()
    expect(name).to_have_value("")
    found = client.get(api + "/api/applications", timeout=10)
    found.raise_for_status()
    records = [row for row in found.json() if row["email"] == "visual-regression@example.test"]
    assert len(records) == 1
    assert records[0]["birth_date"] == expected_birth_date
    browser.close()
    return snapshots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for side in ("base", "branch"):
        parser.add_argument(f"--{side}-ui", required=True)
        parser.add_argument(f"--{side}-api", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as engine:
        baseline = exercise(engine, args.base_ui, args.base_api, args.out, "main")
        branch = exercise(engine, args.branch_ui, args.branch_api, args.out, "refactor")
    for step in baseline:
        assert baseline[step].size == branch[step].size, (step, baseline[step].size, branch[step].size)
        assert matches(baseline[step], branch[step]), f"{step}: screenshots differ"
    print(f"{len(baseline)} screens match; both candidate submissions verified")


if __name__ == "__main__":
    main()
