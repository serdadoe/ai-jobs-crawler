"""Mindrift (Toloka): mindrift.ai/apply.

The "Active projects" cards on mindrift.ai/apply are the open projects (25 on 13 Dec 2026).
Each card links to a posting on Toloka's Workable board (apply.workable.com/toloka-ai/j/CODE)
and shows the pay Mindrift advertises ("up to $110/hr", "$3 per clip"). The Workable board
itself holds about 830 postings, mostly copies of the same few projects per city or under
reworded titles, so the cards are the list and Workable supplies each project's description,
location and posting date (public API, one request per project).
"""

from __future__ import annotations

import asyncio
import html
import re

import httpx

from crawler.parsers import _number, make_job

PAGE = 'https://mindrift.ai/apply'
DETAIL = 'https://apply.workable.com/api/v2/accounts/toloka-ai/jobs/{code}'
POSTING = 'https://apply.workable.com/toloka-ai/j/{code}/'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': 'text/html,application/json'}
CARD = re.compile(r'<a [^>]*href="https://apply\.workable\.com/toloka-ai/j/([A-Z0-9]{6,12})[^"]*"[^>]*>(.*?)</a>', re.S)
PAY_HOURLY = re.compile(r'(up\s*to\s*)?\$\s*\|?\s*(\d[\d,.]*)\s*\|?\s*/\s*(?:hr|hour)', re.I)


def _card_text(inner: str) -> list[str]:
    parts = [html.unescape(p).strip() for p in re.split(r'<[^>]+>', inner)]
    return [p for p in parts if p and p != '●']


def read_cards(page: str) -> list[dict]:
    cards: dict[str, dict] = {}
    for code, inner in CARD.findall(page):
        if code in cards:
            continue  # each card appears twice (desktop and mobile layouts)
        parts = _card_text(inner)
        # The label after the pay: "Open" until Dec 2026, now "Apply". A closed card says "Closed" or has none.
        label = next((p for p in parts if p in ('Open', 'Apply', 'Closed')), 'Closed')
        if label == 'Closed':
            continue
        title = parts[0]
        pay = ' '.join(parts[1:parts.index(label)])
        cards[code] = {'code': code, 'title': title, 'pay': pay}
    return list(cards.values())


def card_pay(pay: str) -> dict:
    flat = pay.replace(' ', '')
    m = PAY_HOURLY.search(flat)
    if m:
        rate = _number(m.group(2).replace(',', ''))
        if m.group(1):
            return {'pay_max': rate, 'pay_currency': 'USD', 'pay_unit': 'hour'}
        return {'pay_min': rate, 'pay_max': rate, 'pay_currency': 'USD', 'pay_unit': 'hour'}
    return {'pay_text': re.sub(r'\$\s+', '$', pay)} if pay else {}


def place(detail: dict) -> str:
    spots = [l for l in detail.get('locations') or [] if isinstance(l, dict)]
    if detail.get('workplace') == 'on_site' or (spots and any(l.get('city') for l in spots) and not detail.get('remote')):
        names = [', '.join(x for x in (l.get('city'), l.get('country')) if x) for l in spots]
        return '; '.join(dict.fromkeys(n for n in names if n)) or 'On-site'
    countries = list(dict.fromkeys(l.get('country') for l in spots if l.get('country')))
    return f"Remote (eligible: {', '.join(countries)})" if countries else 'Remote'


async def crawl(site: dict, stat: dict) -> list[dict]:
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        r = await client.get(PAGE)
        r.raise_for_status()
        cards = read_cards(r.text)
        stat['listed'] = len(cards)
        stat['roles'] = len(cards)
        jobs = []
        for card in cards:
            await asyncio.sleep(0.3)
            try:
                resp = await client.get(DETAIL.format(code=card['code']))
                resp.raise_for_status()
                d = resp.json()
            except (httpx.HTTPError, ValueError):  # no details: leave it out, the saved copy stays
                stat['errors'] += 1
                continue
            description = ''.join(d.get(k) or '' for k in ('description', 'requirements', 'benefits'))
            if card.get('pay'):
                description += f"<p>Pay shown on mindrift.ai: {html.escape(card['pay'])}</p>"
            jobs.append(make_job(
                site['platform'], card['code'], card['title'] or d.get('title', ''), POSTING.format(code=card['code']),
                location=place(d), employment_type='Freelance',
                description=description, posted_at=d.get('published'),
                **card_pay(card.get('pay', '')),
            ))
        return jobs
