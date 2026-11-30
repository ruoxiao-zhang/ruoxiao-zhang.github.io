#!/usr/bin/env python3
"""One-time, user-authorized submission to Steel's 2027 Summer intern job.

Safety: submit exactly once, no retries, no fake eligibility answers, no credentials.
This script exists separately from the daily discovery workflow.
"""
import asyncio
import json
import re
import tempfile
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

JOB_URL = "https://jobs.ashbyhq.com/steel/5fbdbebf-ddb2-4264-a941-3ab6d475208c"
RESUME_URL = "https://ruoxiao-zhang.github.io/resources/resume.pdf"
NAME = "Ruoxiao Zhang"
EMAIL = "r583zhan@uwaterloo.ca"
GITHUB = "https://github.com/ruoxiao-zhang"

def get_pdf(target):
    req = urllib.request.Request(RESUME_URL, headers={"User-Agent": "InternRadar/1.0"})
    with urllib.request.urlopen(req, timeout=40) as res:
        payload = res.read(5_000_001)
    if not (payload.startswith(b"%PDF-") and 8_000 < len(payload) < 5_000_000):
        raise RuntimeError("Resume URL did not yield valid PDF")
    target.write_bytes(payload)

async def field(page, label, css_fallbacks):
    for spec in [page.get_by_label(re.compile(label, re.I)), *[page.locator(s) for s in css_fallbacks]]:
        try:
            count = await spec.count()
            for i in range(count):
                element = spec.nth(i)
                if await element.is_visible() and await element.is_enabled():
                    return element
        except Exception:
            pass
    return None

async def fill(page, label, css_fallbacks, value):
    el = await field(page, label, css_fallbacks)
    if el is None:
        raise RuntimeError(f"Required application input unavailable: {label}")
    await el.fill(value)
    return True

async def main():
    audit = {"company":"Steel", "position":"Software Engineer Intern (Summer 2027)",
             "application_url":JOB_URL, "resume_uploaded":False,
             "form_validated":False, "submit_clicked":False, "success_confirmed":False,
             "outcome":"not_started"}
    with tempfile.TemporaryDirectory() as tmp:
        pdf=Path(tmp)/"Ruoxiao_Zhang_Resume.pdf"
        get_pdf(pdf)
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True, args=["--no-sandbox","--disable-dev-shm-usage"])
            page = await browser.new_page(locale="en-CA", viewport={"width":1440,"height":1000})
            page.set_default_timeout(15000)
            resp = await page.goto(JOB_URL,wait_until="domcontentloaded",timeout=65000)
            await page.wait_for_timeout(2500)
            if resp is None or resp.status >= 400:
                raise RuntimeError("Posting not accessible")
            visible = (await page.locator("body").inner_text())[:12000]
            if "Software Engineer Intern (Summer 2027)" not in visible or "Toronto" not in visible:
                raise RuntimeError("Job title/location changed since verification")
            uploads=page.locator('input[type="file"]')
            if await uploads.count()==0:
                # Ashby has a separate application route; a job landing page can lazy-load the form.
                await page.goto(JOB_URL.rstrip("/") + "/application", wait_until="domcontentloaded", timeout=65000)
                await page.wait_for_timeout(4500)
            if await uploads.count()==0:
                for target in [page.get_by_role("button", name=re.compile(r"apply",re.I)),
                               page.get_by_role("link", name=re.compile(r"apply",re.I)),
                               page.get_by_text("Apply", exact=True)]:
                    if await target.count():
                        try:
                            await target.first.click(timeout=4000)
                            await page.wait_for_timeout(1800)
                            if await uploads.count():
                                break
                        except Exception:
                            continue
            if await uploads.count()==0:
                print("FORM_NAV_DIAGNOSTIC",json.dumps({"url":page.url,
                       "title":await page.title(),
                       "body_preview":(await page.locator("body").inner_text())[:800],
                       "input_count":await page.locator("input").count()},ensure_ascii=False))
                raise RuntimeError("Resume uploader not available")
            await uploads.first.set_input_files(str(pdf))
            await page.wait_for_timeout(1700)
            selected = await uploads.first.evaluate("e => Array.from(e.files||[]).map(f=>f.name)")
            if pdf.name not in selected:
                raise RuntimeError("Resume file did not attach")
            audit["resume_uploaded"]=True
            await fill(page, r"^\s*Name\b",['input[name*="name" i]', 'input[autocomplete="name"]'],NAME)
            await fill(page, r"^\s*Email\b",['input[type="email"]','input[name*="email" i]'],EMAIL)
            gh=await field(page,r"GitHub",['input[name*="github" i]','input[type="url"]'])
            if gh is not None:
                await gh.fill(GITHUB)
            # Do not answer any uncertain demographic/visa/eligibility or declaration questions.
            # Submission is permitted only if mandatory fields are the known Name/Email/Resume.
            labels=await page.locator('label').all_inner_texts()
            required=[]
            for t in labels:
                if re.search(r"\*|required", t,re.I):
                    required.append(re.sub(r"\s+"," ",t).strip()[:90])
            print("FORM_CHECK",json.dumps({"required_label_hints":required[:40], "resume":selected},ensure_ascii=False))
            new_mandatory=[s for s in required if not re.search(r"(^|\W)(name|email|resume|cv)(\W|$)",s,re.I)]
            if new_mandatory:
                audit["outcome"]="blocked_new_mandatory_field"
                print("APPLICATION_RESULT",json.dumps(audit))
                await browser.close()
                return
            if await page.get_by_text(re.compile("I (agree|certify)|work authori[sz]|visa sponsor|citizenship",re.I)).count():
                audit["outcome"]="blocked_declaration_or_eligibility_question"
                print("APPLICATION_RESULT",json.dumps(audit))
                await browser.close()
                return
            if await uploads.first.evaluate("e => e.files?.length || 0") != 1:
                raise RuntimeError("Resume attachment missing before submission")
            name_input=await field(page,r"^\s*Name\b",['input[name*="name" i]','input[autocomplete="name"]'])
            email_input=await field(page,r"^\s*Email\b",['input[type="email"]'])
            if (await name_input.input_value()).strip()!=NAME or (await email_input.input_value()).strip()!=EMAIL:
                raise RuntimeError("Applicant name/email not retained")
            audit["form_validated"]=True
            submit=page.get_by_role("button",name="Submit Application",exact=False)
            if await submit.count()!=1 or not await submit.is_enabled():
                raise RuntimeError("Submit application button unavailable/ambiguous")
            audit["submit_clicked"]=True
            # One click only, with no automatic retry if outcome is ambiguous.
            await submit.click(timeout=15000)
            await page.wait_for_timeout(6500)
            body=(await page.locator("body").inner_text())[-8000:]
            success = bool(re.search(r"thank you for (applying|your application)|application (has been )?(submitted|received)|we.ve received your application|thanks for applying",body,re.I))
            audit["success_confirmed"]=success
            audit["outcome"]="confirmed_submitted" if success else "submit_clicked_confirmation_unknown"
            audit["confirmation_url"]=page.url
            print("APPLICATION_RESULT",json.dumps(audit,ensure_ascii=False))
            await browser.close()
            if not success:
                raise RuntimeError("Clicked Submit but confirmation unverified; do NOT rerun this job blindly")

if __name__=="__main__":
    asyncio.run(main())
