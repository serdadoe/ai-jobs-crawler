"""TELUS Digital AI: telusinternational.ai/opportunities.

The public list (list-job-posts) depends on where the request comes from: on 13-14 Dec 2026
it showed 15 roles from a UK connection and 24 or 18 from GitHub's servers, while all 24
were still open. So the list alone would make roles flicker in and out. This runner takes
the list, adds every TELUS role already on the Codavibe site, and reads each one's public
record: a role stays while TELUS marks it "active" and drops once it closes.
"""

from __future__ import annotations

import asyncio

import httpx

from crawler.parsers import make_job, parse_telus, telus_detail

LIST = 'https://api.telusinternational.ai/apapi/v1/jobs-entry/list-job-posts'
DETAIL = 'https://api.telusinternational.ai/apapi/v1/jobs-entry/job-posts/{id}/public'
SITE_JOBS = 'https://serdadoe.github.io/codavibe-jobs/data/jobs.json'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': 'application/json'}


async def known_ids(client: httpx.AsyncClient) -> list[str]:
    """TELUS roles already published on the site (empty if the site can't be read)."""
    try:
        r = await client.get(SITE_JOBS)
        data = r.json()
    except (httpx.HTTPError, ValueError):
        return []
    jobs = data.get('jobs', []) if isinstance(data, dict) else data
    return [str(j['id']).split(':', 1)[1] for j in jobs or []
            if isinstance(j, dict) and j.get('platform') == 'telus' and ':' in str(j.get('id', ''))]


async def crawl(site: dict, stat: dict) -> list[dict]:
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        r = await client.post(LIST, json={'page': 1, 'limit': 100})
        r.raise_for_status()
        listed = {j['source_id']: j for j in parse_telus(r.json(), site)}
        extra = [i for i in await known_ids(client) if i not in listed]
        stat['listed'] = len(listed)
        stat['rechecked'] = len(extra)
        jobs, closed = [], 0
        for source_id in list(listed) + extra:
            await asyncio.sleep(0.25)
            try:
                resp = await client.get(DETAIL.format(id=source_id))
                gone = resp.status_code in (404, 410) and source_id not in listed
                d = {} if gone else resp.raise_for_status().json()
                record = d.get('data', d)
            except (httpx.HTTPError, ValueError, AttributeError):  # no details: leave it out, the saved copy stays
                stat['errors'] += 1
                continue
            if source_id in listed:
                jobs.append(telus_detail(listed[source_id], d, site))
                continue
            if record.get('status') != 'active' or not record.get('title'):
                closed += 1
                continue
            comp = record.get('compensation') or {}
            base = parse_telus({'data': [{
                'id': source_id, 'title': record['title'],
                'compensation': {'amount': comp.get('amount'), 'currency': comp.get('currency'),
                                 'unit': comp.get('unit'), 'max_amount': comp.get('amount_max_range')},
                'hiring_country': (record.get('country') or {}).get('name') if isinstance(record.get('country'), dict) else '',
                'ctime': (record.get('job_duration') or {}).get('start_date'),
            }]}, site)
            if base:
                jobs.append(telus_detail(base[0], d, site))
        stat['closed'] = closed
        stat['roles'] = len(jobs)
        return jobs
