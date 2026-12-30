"""Rise Data Labs: experts.risedatalabs.com/jobs.

The list page carries every open job in full (125 on 30 Dec 2026) in its Nuxt data, so one request
reads them all. Full-time jobs (its own office roles) are left out. No referral link.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

import httpx

from crawler.parsers import COUNTRY_NAMES, PAY_PERIODS, make_job

BASE = 'https://experts.risedatalabs.com/jobs'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)'}
NUXT = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)


def _names(codes: str) -> list[str]:
    return [COUNTRY_NAMES[c] for c in codes.split()]


# Rise names some areas the United Nations way, which the website doesn't know.
AREAS = {
    'Eastern Asia': ['East Asia'],
    'South-Eastern Asia': ['Southeast Asia'],
    'Western Asia': _names('AE AM AZ BH CY GE IL IQ JO KW LB OM PS QA SA SY TR YE'),
    'Northern Africa': _names('DZ EG EH LY MA SD TN'),
    'Western Africa': _names('BF BJ CI CV GH GM GN GW LR ML MR NE NG SH SL SN TG'),
    'Middle Africa': _names('AO CD CF CG CM GA GQ ST TD'),
    'Eastern Africa': _names('BI DJ ER ET KE KM MG MU MW MZ RE RW SC SO SS TZ UG YT ZM ZW'),
}


def read_nuxt(page: str) -> list[dict]:
    """Nuxt stores its data as one flat list in which every value is the position of another value."""
    flat = json.loads(NUXT.search(page).group(1))

    def value(at: int) -> Any:
        v = flat[at] if at >= 0 else None
        if isinstance(v, dict):
            return {k: value(i) for k, i in v.items()}
        if isinstance(v, list):
            return value(v[1]) if v and isinstance(v[0], str) else [value(i) for i in v]
        return v

    return value(next(v for v in flat if isinstance(v, dict) and 'all-jobs' in v)['all-jobs'])


def read_jobs(page: str, site: dict) -> list[dict]:
    jobs = []
    for j in read_nuxt(page):
        if j['status'] != 'open' or j['contract_type'] == 'full_time':
            continue
        limits = j.get('location_requirements') or {}
        places = [*(limits.get('countries') or []),
                  *(p for area in limits.get('subregions') or [] for p in AREAS.get(area, [area]))]
        place = j.get('location') or 'Remote'
        pay = j.get('hourly_rate_max')
        jobs.append(make_job(
            site['platform'], j['job_id'], j['title'], f"{BASE}/{quote(j['slug'], safe='')}",
            location=f"{place} (eligible: {', '.join(dict.fromkeys(places))})" if places else place,
            employment_type=j['contract_type'].replace('_', ' ').title(),
            pay_min=j.get('hourly_rate_min'), pay_max=pay, pay_currency='USD' if pay else '',
            pay_unit=PAY_PERIODS.get(j.get('rate_type') or '', '') if pay else '',
            description=j.get('description') or '', posted_at=j.get('created_at'),
        ))
    return jobs


async def crawl(site: dict, stat: dict) -> list[dict]:
    async with httpx.AsyncClient(headers=HEADERS, timeout=60, follow_redirects=True) as client:
        r = await client.get(BASE)
    r.raise_for_status()
    jobs = read_jobs(r.text, site)
    stat['listed'] = stat['roles'] = len(jobs)
    return jobs
