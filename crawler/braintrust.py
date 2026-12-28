"""Braintrust: app.usebraintrust.com/jobs, a freelance marketplace with AI-training work among other jobs.

The list pages are server-rendered, 20 jobs a page (161 jobs on 28 Dec 2026). Only the AI-training
work is kept: postings by the clients in AI_CLIENTS (AI labs and data companies, whose titles do not
always say "AI training") and any other posting whose title says so. Each kept job's own page gives
the full location list, pay and description. robots.txt closes /api, so only the pages are read.
No referral link.
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup

from crawler.parsers import COUNTRY_NAMES, make_job, rws_number

BASE = 'https://app.usebraintrust.com'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': 'text/html'}
MAX_PAGES = 40
AI_CLIENTS = {'Google DeepMind', 'Leading AI Lab', 'Outlier', 'Turing', 'DATAmundi', 'Toloka AI B.V.', 'Scaler AI Labs'}
AI_TITLE = re.compile(r'\bAI[ -](?:training|trainer|evaluat|annotat|data collection)|\bspeech data\b|\bdata annotat', re.I)
RATE = re.compile(r'\$([\d,.]+)(?:\s*–\s*\$?([\d,.]+))?(?:/(hr|task|mo|yr))?')
UNITS = {'hr': 'hour', 'task': 'task', 'mo': 'month', 'yr': 'year'}
AGO = re.compile(r'Posted (an?|\d+) (minute|hour|day|month|year)s? ago')
AGO_DAYS = {'minute': 0, 'hour': 1 / 24, 'day': 1, 'month': 30, 'year': 365}


def read_cards(page: str) -> list[dict]:
    """Every job card on a list page: id, client, title."""
    cards = []
    for card in BeautifulSoup(page, 'html.parser').select('article[data-job-card]'):
        client, title = card.select_one('[data-employer-panel] p'), card.find('h3')
        if title:
            cards.append({'id': card['data-job-card'], 'client': client.get_text(' ', strip=True) if client else '',
                          'title': title.get_text(' ', strip=True)})
    return cards


def is_ai_work(card: dict) -> bool:
    return card['client'] in AI_CLIENTS or bool(AI_TITLE.search(card['title']))


def read_pay(rate: str, payment: str) -> dict:
    """'$75 – $90/hr' -> 75-90 USD an hour. '$23' with payment "Fixed price" or "Fixed project" is one-time."""
    m = RATE.fullmatch(rate)
    unit = UNITS.get(m.group(3)) or ('one-time' if payment.startswith('Fixed') else '') if m else ''
    if not unit:
        return {'pay_text': rate}
    low = rws_number(m.group(1))
    return {'pay_min': low, 'pay_max': rws_number(m.group(2)) if m.group(2) else low, 'pay_currency': 'USD', 'pay_unit': unit}


def read_posted(text: str) -> str | None:
    """'Posted 12 days ago' -> that day."""
    # shortcut: "2 months ago" is only right to the month; read an exact date if the page ever shows one
    m = AGO.search(text)
    if not m:
        return None
    count = int(m.group(1)) if m.group(1).isdigit() else 1
    return (datetime.now(timezone.utc) - timedelta(days=count * AGO_DAYS[m.group(2)])).strftime('%Y-%m-%dT00:00:00Z')


def read_places(lines: list[str]) -> list[str]:
    """What the page lists under "Location and time zone": countries, regions, 'Iowa, USA' or 'Dallas, TX, USA'."""
    if 'Location and time zone' not in lines:
        return []
    places = []
    for line in lines[len(lines) - lines[::-1].index('Location and time zone'):]:
        if line == 'Locations':
            continue
        if line == 'Time zones' or line.endswith('.'):  # "These locations are a preference, ..."
            break
        if line != 'Work from anywhere':
            places.append(re.sub(r' only$', '', line))
    return places


def country(place: str) -> str:
    last = place.split(', ')[-1]
    return 'United States' if last == 'USA' else COUNTRY_NAMES.get(last, last)


def read_job(job_id: str, page: str, site: dict) -> dict | None:
    soup = BeautifulSoup(page, 'html.parser')
    for tag in soup(['script', 'style', 'svg']):
        tag.decompose()
    title = soup.find('h1')
    heading = soup.find('h2', string='Job description')
    body = heading.find_next_sibling() if heading else None
    if not title or not body:
        return None
    facts = {dt.get_text(strip=True): dt.find_next('dd').get_text(' ', strip=True) for dt in soup.find_all('dt') if dt.find_next('dd')}
    rate = soup.find('h2', string='Rate')
    lines = soup.get_text('\n', strip=True).split('\n')
    places = read_places(lines)
    # A job without "Work setup" that names only cities is done in person (a study in New York).
    in_person = places and all(p.count(', ') == 2 for p in places)
    setup = facts.get('Work setup') or ('On-site' if in_person else 'Remote')
    countries = ', '.join(dict.fromkeys(map(country, places)))
    return make_job(
        site['platform'], job_id, title.get_text(' ', strip=True), f'{BASE}/jobs/{job_id}',
        location=f'{setup} (eligible: {countries})' if countries else setup,
        employment_type=facts.get('Job type', 'Freelance'), description=str(body),
        posted_at=read_posted(' '.join(lines)),
        **read_pay(rate.find_next('p').get_text('', strip=True) if rate else '', facts.get('Payment', '')),
    )


async def crawl(site: dict, stat: dict) -> list[dict]:
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        cards: dict[str, dict] = {}
        for page in range(1, MAX_PAGES + 1):
            r = await client.get(f'{BASE}/jobs', params={'page': page})
            r.raise_for_status()
            new = [c for c in read_cards(r.text) if c['id'] not in cards]
            if not new:
                break
            cards.update((c['id'], c) for c in new)
            await asyncio.sleep(0.4)
        stat['listed'] = len(cards)
        jobs = []
        for card in filter(is_ai_work, cards.values()):
            job = None
            try:
                r = await client.get(f"{BASE}/jobs/{card['id']}")
                if r.status_code == 200:
                    job = read_job(card['id'], r.text, site)
            except httpx.HTTPError:
                pass
            if job:
                jobs.append(job)
            else:  # leave it out, the saved copy stays
                stat['errors'] += 1
            await asyncio.sleep(0.4)
        stat['roles'] = len(jobs)
        return jobs
