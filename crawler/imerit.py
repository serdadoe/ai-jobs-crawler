"""iMerit: the iMerit Scholars job board, scholars.net/en/jobs.

iMerit's careers page sends contributors to Scholars. Its job list is server-rendered, 12 roles
a page (27 roles on 3 pages on 14 Dec 2026), and each role has a public page with the project
dates, the countries you can apply from (all of them, under "Eligible countries"), the contract
type and the description. Pay is rarely stated; when the description gives an hourly rate it is
read. Apply goes through a Scholars account; there is no referral link.
"""

from __future__ import annotations

import asyncio
import html
import re
from datetime import datetime

import httpx

from crawler.parsers import _number, make_job

BASE = 'https://scholars.net'
LIST = BASE + '/en/jobs?page={page}'
JOB = BASE + '/en/jobs/{id}'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': 'text/html'}
MAX_PAGES = 20
DATES = re.compile(r'^([A-Z][a-z]+ \d{1,2}, \d{4})(?:\s*-\s*([A-Z][a-z]+ \d{1,2}, \d{4}))?$')
HOURLY = re.compile(r'\$\s?(\d+(?:\.\d+)?)(?:\s*(?:-|–|to)\s*\$?\s?(\d+(?:\.\d+)?))?\s*(?:USD\s*)?(?:/|per)\s*(?:hour|hr)\b', re.I)


def plain(page: str) -> list[str]:
    """The page as lines of text, in reading order."""
    page = re.sub(r'<(script|style)[\s\S]*?</\1>', '', page)
    page = re.sub(r'<(br|/p|/li|/h\d|/div|/span|/a|/button)[^>]*>', '\n', page)
    text = html.unescape(re.sub(r'<[^>]+>', '', page))
    return [line.strip() for line in text.split('\n') if line.strip()]


def job_ids(page: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r'href="/en/jobs/(\d+)"', page)))


def read_job(job_id: str, page: str, site: dict) -> dict | None:
    lines = plain(page)
    try:
        top = next(i for i, l in enumerate(lines) if l.startswith('Back to home'))
    except StopIteration:
        return None
    title = lines[top][len('Back to home'):].strip() or (lines[top + 1] if top + 1 < len(lines) else '')
    i = top + 1 if lines[top] != 'Back to home' else top + 2
    if i < len(lines) and lines[i].startswith('by '):
        i += 1
    posted = None
    m = DATES.match(lines[i]) if i < len(lines) else None
    if m:
        try:
            posted = datetime.strptime(m.group(1), '%B %d, %Y').strftime('%Y-%m-%dT00:00:00Z')
        except ValueError:
            posted = None
        i += 1
    places = lines[i] if i < len(lines) else ''
    i += 1
    if places.startswith('Eligible countries'):  # many countries: a cut-off list here, the full one below
        i += 1
    kind = lines[i] if i < len(lines) and re.search(r'contract|employ|freelance|part|full', lines[i], re.I) else ''
    if kind:
        i += 1
    workplace = lines[i] if i < len(lines) and lines[i] in ('Remote', 'Hybrid', 'On-site', 'Onsite') else 'Remote'
    if lines[i:i + 1] == [workplace]:
        i += 1
    if i + 1 < len(lines) and lines[i].startswith('You can apply if'):
        places = lines[i + 1]
        i += 2
    end = next((k for k in range(i, len(lines)) if lines[k] == 'Frequently asked questions'), len(lines))
    body = lines[i:end]
    if not title or not body:
        return None
    description = '\n'.join(body)
    if m:
        description += f'\nProject dates: {m.group(1)}' + (f' to {m.group(2)}.' if m.group(2) else '.')
    pay = HOURLY.search(description)
    low = _number(pay.group(1)) if pay else None
    high = _number(pay.group(2)) if pay and pay.group(2) else low
    places = re.sub(r'\s*\+\d+$', '', places.replace(' & ', ' and ').strip())
    location = f'{workplace} (eligible: {places})' if places else workplace
    return make_job(
        site['platform'], job_id, re.sub(r'\s+\(Remote\)$', '', title), JOB.format(id=job_id),
        location=location, employment_type=kind or 'Contract',
        pay_min=low, pay_max=high, pay_currency='USD' if low else '', pay_unit='hour' if low else '',
        description=description, posted_at=posted,
    )


async def crawl(site: dict, stat: dict) -> list[dict]:
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        ids: list[str] = []
        for page in range(1, MAX_PAGES + 1):
            r = await client.get(LIST.format(page=page))
            r.raise_for_status()
            new = [x for x in job_ids(r.text) if x not in ids]
            if not new:
                break
            ids.extend(new)
            await asyncio.sleep(0.4)
        stat['listed'] = len(ids)
        jobs = []
        for job_id in ids:
            job = None
            try:
                r = await client.get(JOB.format(id=job_id))
                if r.status_code == 200:
                    job = read_job(job_id, r.text, site)
            except httpx.HTTPError:
                pass
            if job:
                jobs.append(job)
            else:
                stat['errors'] += 1
            await asyncio.sleep(0.4)
        stat['roles'] = len(jobs)
        return jobs
