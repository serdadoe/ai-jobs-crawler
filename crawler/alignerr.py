"""Alignerr (Labelbox): www.alignerr.com/jobs.

The public list (/api/jobs?limit=120&offset=N, about 5,600 rows) repeats each role many times:
one copy per city for job-board adverts ("Charlotte-area attorneys..."), all sharing one
masterJobId. The crawler groups the list by title (one title = one master role), reads one
job page per role to find its master, and reads the master page (__NEXT_DATA__) for the full
description and hourly range. Each role is listed once, linked to its master page.

The master's "location" is a company default ("United States", even for roles advertised
worldwide), so roles are listed as Remote; country limits stated in the description are
picked up by the site's summary step.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx

from crawler.parsers import make_job

BASE = 'https://www.alignerr.com'
PAGE = 120  # the API's largest page
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': 'text/html,application/json'}
NEXT_DATA = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
CITY_COPY = re.compile(r'-area\b', re.I)


async def _get(client: httpx.AsyncClient, url: str, **kw) -> httpx.Response:
    for attempt in range(3):
        try:
            r = await client.get(url, **kw)
            if r.status_code < 500 and r.status_code != 429:
                return r
        except httpx.HTTPError:
            if attempt == 2:
                raise
        await asyncio.sleep(2 * (attempt + 1))
    return r


async def _page_job(client: httpx.AsyncClient, job_id: str) -> tuple[dict | None, str]:
    r = await _get(client, f'{BASE}/jobs/{job_id}')
    if r.status_code != 200:
        return None, ''
    found = NEXT_DATA.search(r.text)
    if not found:
        return None, ''
    props = json.loads(found.group(1)).get('props', {}).get('pageProps', {})
    return props.get('job'), props.get('formattedHtml') or ''


async def crawl(site: dict, stat: dict) -> list[dict]:
    limit = asyncio.Semaphore(int(site.get('concurrency', 4)))
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        rows: list[dict] = []
        offset, total = 0, None
        while total is None or offset < total:
            r = await _get(client, f'{BASE}/api/jobs', params={'limit': PAGE, 'offset': offset})
            if r.status_code in (401, 403):
                stat['blocked'] = True
                stat['errors'] += 1
                return []
            r.raise_for_status()
            data = r.json()
            total = int(data.get('total') or 0)
            batch = data.get('jobs') or []
            rows.extend(batch)
            if len(batch) < PAGE:
                break
            offset += PAGE
        stat['listed'] = len(rows)

        roles: dict[str, list[dict]] = {}
        for row in rows:
            if row.get('title') and row.get('id'):
                roles.setdefault(row['title'].strip(), []).append(row)
        stat['roles'] = len(roles)

        async def one(title: str, copies: list[dict]) -> dict | None:
            # A copy without a city line is usually the master itself: one request instead of two.
            copies = sorted(copies, key=lambda c: (bool(CITY_COPY.search(c.get('description') or '')), c['id']))
            async with limit:
                try:
                    job, html = await _page_job(client, copies[0]['id'])
                    if not job:
                        stat['errors'] += 1
                        return None
                    master_id = job.get('masterJobId') or job.get('id')
                    if master_id != job.get('id'):
                        master, master_html = await _page_job(client, master_id)
                        if master:
                            job, html = master, master_html
                        else:
                            master_id = job.get('id')
                except (httpx.HTTPError, ValueError):
                    stat['errors'] += 1
                    return None
            if job.get('isActive') is False:
                return None
            low, high = _num(job.get('lowerBoundHourlyRate')), _num(job.get('upperBoundHourlyRate'))
            hourly = str(job.get('salaryType') or 'HOURLY').upper() == 'HOURLY'
            return make_job(
                site['platform'], master_id, job.get('name') or title, f'{BASE}/jobs/{master_id}',
                location='Remote',
                employment_type=str(job.get('jobType') or 'contract').replace('_', ' ').capitalize(),
                pay_min=low, pay_max=high or low,
                pay_currency='USD' if (low or high) else '',
                pay_unit='hour' if (low or high) and hourly else '',
                description=html or job.get('htmlLongDescription') or job.get('longDescription') or job.get('shortDescription') or '',
                posted_at=job.get('firstPostDate') or job.get('createdAt'),
            )

        results = await asyncio.gather(*(one(t, c) for t, c in roles.items()))
        return [j for j in results if j]


def _num(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None
