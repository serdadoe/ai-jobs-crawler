"""Turn raw API responses into one common job shape.

Every parser returns a list of dicts built with make_job(), so the rest of the
pipeline (and n8n) only ever sees one schema, whatever the source.
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timezone
from typing import Any, Callable

from bs4 import BeautifulSoup

MAX_DESCRIPTION_CHARS = 20_000
BLOCK_TAGS = ['p', 'div', 'li', 'ul', 'ol', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'section', 'article']


def clean_text(value: Any) -> str:
    """HTML (escaped or not) -> plain text with tidy whitespace."""
    if value is None:
        return ''
    text = html.unescape(str(value))
    if '<' in text and '>' in text:
        soup = BeautifulSoup(text, 'html.parser')
        for br in soup.find_all('br'):
            br.replace_with('\n')
        for block in soup.find_all(BLOCK_TAGS):
            block.append('\n')
        text = soup.get_text()
    text = re.sub(r'[ \t\r\f\v]+', ' ', text)
    text = '\n'.join(line.strip() for line in text.split('\n'))
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()[:MAX_DESCRIPTION_CHARS]


def to_iso(value: Any) -> str | None:
    """Accept ISO strings or epoch milliseconds; return an ISO-8601 UTC string."""
    if value in (None, ''):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    return str(value)


def make_job(
    platform: str,
    source_id: Any,
    title: str,
    url: str,
    *,
    location: str = '',
    employment_type: str = '',
    pay_text: str = '',
    pay_min: float | None = None,
    pay_max: float | None = None,
    pay_currency: str = '',
    pay_unit: str = '',
    description: str = '',
    posted_at: Any = None,
) -> dict:
    sid = str(source_id) if source_id not in (None, '') else hashlib.sha1(url.encode()).hexdigest()[:16]
    desc = clean_text(description)
    return {
        'job_key': f'{platform}:{sid}',
        'platform': platform,
        'source_id': sid,
        'title': clean_text(title),
        'url': url,
        'location': clean_text(location),
        'employment_type': clean_text(employment_type),
        'pay_text': clean_text(pay_text),
        'pay_min': pay_min,
        'pay_max': pay_max,
        'pay_currency': pay_currency or '',
        'pay_unit': pay_unit or '',
        'description': desc,
        'content_hash': hashlib.sha1(desc.encode()).hexdigest(),
        'posted_at': to_iso(posted_at),
        'scraped_at': datetime.now(timezone.utc).isoformat(),
    }


def dig(data: Any, path: str | None) -> Any:
    """Read a dotted path such as 'data.listings' or 'rate.min'. '' returns data itself."""
    if not path:
        return data
    for part in path.split('.'):
        if isinstance(data, list) and part.isdigit():
            data = data[int(part)] if int(part) < len(data) else None
        elif isinstance(data, dict):
            data = data.get(part)
        else:
            return None
    return data


# ---------- ATS parsers (public job-board APIs) ----------

def parse_greenhouse(data: dict, site: dict) -> list[dict]:
    jobs = []
    for j in data.get('jobs', []):
        ranges = j.get('pay_input_ranges') or []
        pay_min = pay_max = None
        currency = ''
        if ranges:
            r = ranges[0]
            pay_min = (r.get('min_cents') or 0) / 100 or None
            pay_max = (r.get('max_cents') or 0) / 100 or None
            currency = r.get('currency_type') or ''
        jobs.append(make_job(
            site['platform'], j.get('id'), j.get('title', ''), j.get('absolute_url', ''),
            location=(j.get('location') or {}).get('name', ''),
            pay_min=pay_min, pay_max=pay_max, pay_currency=currency,
            description=j.get('content', ''),
            posted_at=j.get('first_published') or j.get('updated_at'),
        ))
    return jobs


def parse_lever(data: list, site: dict) -> list[dict]:
    jobs = []
    for j in data if isinstance(data, list) else []:
        cats = j.get('categories') or {}
        salary = j.get('salaryRange') or {}
        jobs.append(make_job(
            site['platform'], j.get('id'), j.get('text', ''), j.get('hostedUrl', ''),
            location=cats.get('location', ''),
            employment_type=cats.get('commitment', ''),
            pay_min=salary.get('min'), pay_max=salary.get('max'),
            pay_currency=salary.get('currency', ''), pay_unit=salary.get('interval', ''),
            description=j.get('descriptionPlain') or j.get('description', ''),
            posted_at=j.get('createdAt'),
        ))
    return jobs


def parse_ashby(data: dict, site: dict) -> list[dict]:
    jobs = []
    for j in data.get('jobs', []):
        if j.get('isListed') is False:
            continue
        comp = j.get('compensation') or {}
        jobs.append(make_job(
            site['platform'], j.get('id'), j.get('title', ''), j.get('jobUrl', ''),
            location=j.get('location', ''),
            employment_type=j.get('employmentType', ''),
            pay_text=comp.get('compensationTierSummary') or comp.get('scrapeableCompensationSalarySummary') or '',
            description=j.get('descriptionPlain') or j.get('descriptionHtml', ''),
            posted_at=j.get('publishedAt'),
        ))
    return jobs


# ---------- platform parsers (a platform's own public JSON) ----------

MERCOR_PAY_UNITS = {'hourly': 'hour', 'per-task': 'task', 'one-time': 'one-time'}


def parse_mercor(data: dict, site: dict) -> list[dict]:
    """aws.api.mercor.com/work/listings-explore-page: every active public listing in one response."""
    jobs = []
    for j in data.get('listings', []):
        if j.get('status', 'active') != 'active' or j.get('isPrivate') or j.get('disableApplications'):
            continue
        listing_id = j.get('listingId')
        location = j.get('location') or ''
        eligible = j.get('eligibleLocation') or []
        if eligible:
            location = f"{location} (eligible: {', '.join(eligible)})" if location else ', '.join(eligible)
        frequency = j.get('payRateFrequency') or ''
        jobs.append(make_job(
            site['platform'], listing_id, j.get('title', ''), f'https://work.mercor.com/jobs/{listing_id}',
            location=location,
            employment_type=j.get('commitment') or '',
            pay_min=j.get('rateMin'), pay_max=j.get('rateMax'), pay_currency='USD',
            pay_unit=MERCOR_PAY_UNITS.get(frequency, frequency),
            description=j.get('description', ''),
            posted_at=j.get('postedAt') or j.get('createdAt'),
        ))
    return jobs


MERIDIAL_PAY_UNITS = {'hourly': 'hour', 'per_task': 'task', 'per-task': 'task'}


def parse_meridial_marketplace(data: dict, site: dict) -> list[dict]:
    """api.marketplace.inv.tech/marketplace/opportunities/public: 20 per page, no description without login."""
    jobs = []
    for o in data.get('opportunities', []):
        opp_id = o.get('id')
        unit = o.get('rateUnit') or ''
        jobs.append(make_job(
            site['platform'], opp_id, o.get('name', ''), f'https://marketplace.inv.tech/invi/opportunity/{opp_id}',
            pay_min=o.get('payRateMin'), pay_max=o.get('payRateMax'),
            pay_currency='USD' if o.get('payRateMin') or o.get('payRateMax') else '',
            pay_unit=MERIDIAL_PAY_UNITS.get(unit, unit),
            posted_at=o.get('postedAt'),
        ))
    return jobs


def parse_generic(data: Any, site: dict) -> list[dict]:
    """For a platform's own JSON endpoint (found in DevTools).

    sites.json tells it where the list is (items_path) and which key holds
    each field (fields). url_template builds the public URL when the JSON has
    no URL field, e.g. "https://example.com/jobs/{source_id}".
    """
    items = dig(data, site.get('items_path', '')) or []
    f = site.get('fields', {})
    jobs = []
    for item in items:
        def get(name: str) -> Any:
            return dig(item, f[name]) if f.get(name) else None

        sid = get('source_id')
        url = get('url') or site.get('url_template', '{source_id}').format(source_id=sid)
        jobs.append(make_job(
            site['platform'], sid, get('title') or '', url,
            location=get('location') or '',
            employment_type=get('employment_type') or '',
            pay_text=get('pay_text') or '',
            pay_min=get('pay_min'), pay_max=get('pay_max'),
            pay_currency=get('pay_currency') or site.get('pay_currency', ''),
            pay_unit=get('pay_unit') or site.get('pay_unit', ''),
            description=get('description') or '',
            posted_at=get('posted_at'),
        ))
    return jobs


JSON_PARSERS: dict[str, Callable[[Any, dict], list[dict]]] = {
    'greenhouse': parse_greenhouse,
    'lever': parse_lever,
    'ashby': parse_ashby,
    'mercor': parse_mercor,
    'meridial_marketplace': parse_meridial_marketplace,
    'generic': parse_generic,
}
