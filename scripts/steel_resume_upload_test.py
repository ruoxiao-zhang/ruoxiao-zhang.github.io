#!/usr/bin/env python3
"""Upload a real PDF into Steel's Ashby application form, without submitting."""
import asyncio
import json
import tempfile
import urllib.request
from pathlib import Path
from playwright.async_api import async_playwright

JOB_URL = "https://jobs.ashbyhq.com/steel/5fbdbebf-ddb2-4264-a941-3ab6d475208c"
RESUME_URL = "https://ruoxiao-zhang.github.io/resources/resume.pdf"

def download_pdf(path):
    req = urllib.request.Request(RESUME_URL, headers={"User-Agent": "InternRadar/1.0"})
    with urllib.request.urlopen(req, timeout=25) as response:
        data = response.read(8 * 1024 * 1024 + 1)
    if not data.startswith(b"%PDF-") or not 1000 < len(data) < 8 * 1024 * 1024:
        raise ValueError("PDF download/validation failed")
    path.write_bytes(data)
    return len(data)

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "resume.pdf"
        size = download_pdf(pdf)
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
            page = await browser.new_page(locale="en-CA", viewport={"width": 1440, "height": 960})
            page.set_default_timeout(15000)
            response = await page.goto(JOB_URL, wait_until="domcontentloaded", timeout=65000)
            await page.wait_for_timeout(2500)
            inputs = page.locator('input[type="file"]')
            if await inputs.count() == 0:
                for selector in ["text=Apply for this job", "text=Apply Now", "text=Apply", 'button:has-text("Apply")']:
                    try:
                        await page.locator(selector).first.click(timeout=2500)
                        await page.wait_for_timeout(1000)
                        if await inputs.count():
                            break
                    except Exception:
                        continue
            count = await inputs.count()
            result = {
                "job_url": JOB_URL,
                "http_status": response.status if response else None,
                "resume_downloaded": size > 1000,
                "resume_pdf_bytes": size,
                "file_inputs_detected": count,
                "pdf_attached": False,
                "upload_ui_confirmed": False,
                "submitted": False
            }
            if count == 0:
                print(json.dumps(result))
                raise RuntimeError("Application did not expose a file upload input")
            await inputs.first.set_input_files(str(pdf))
            await page.wait_for_timeout(3000)
            names = await inputs.first.evaluate("el => Array.from(el.files || []).map(f => f.name)")
            file_chip = await page.get_by_text("resume.pdf", exact=False).count() > 0
            result["pdf_attached"] = "resume.pdf" in names or file_chip
            result["upload_ui_confirmed"] = bool(file_chip)
            result["browser_file_names"] = names
            result["submit_button_present"] = await page.get_by_text("Submit Application").count() > 0
            print(json.dumps(result))
            await browser.close()
            if not result["pdf_attached"]:
                raise RuntimeError("File did not persist after set_input_files")
if __name__ == "__main__":
    asyncio.run(main())
