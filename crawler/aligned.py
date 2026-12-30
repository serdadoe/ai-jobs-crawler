"""Aligned: alignedhq.ai/opportunities.

The page carries every open role in full (15 on 30 Dec 2026), so one request reads them all. All are
remote, worldwide contract work. app.alignedhq.ai is only the sign-up and work app. No referral link.
"""

from __future__ import annotations

import json
import re

import httpx

from crawler.parsers import PAY_PERIODS, make_job, markdown_to_text

BASE = 'https://alignedhq.ai/opportunities'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)'}
DATA = 'window.__INITIAL_DATA__='


def read_roles(page: str, site: dict) -> list[dict]:
    data = json.JSONDecoder().raw_decode(page[page.index(DATA) + len(DATA):])[0]
    jobs = []
    for o in data['opportunities']:
        if o['status'] != 'active':
            continue
        pay = o.get('salaryRange') or {}
        text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', o.get('description') or o.get('summary') or '')
        jobs.append(make_job(
            site['platform'], o['id'], o['title'], f"{BASE}/{o['slug']}", location='Remote', employment_type='Contract',
            pay_min=pay.get('min'), pay_max=pay.get('max'), pay_currency=pay.get('currency') or '',
            pay_unit=PAY_PERIODS.get(pay.get('period') or '', ''),
            description=markdown_to_text(text), posted_at=o.get('postedDate'),
        ))
    return jobs


async def crawl(site: dict, stat: dict) -> list[dict]:
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        r = await client.get(BASE)
    r.raise_for_status()
    jobs = read_roles(r.text, site)
    stat['listed'] = stat['roles'] = len(jobs)
    return jobs
