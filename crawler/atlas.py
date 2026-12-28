"""Atlas Capture: www.atlascapture.io.

Atlas has no job board: people film everyday chores at home with an iPhone app and are paid per
approved hour. That one standing offer (www.atlascapture.io/opportunities) is listed, with the
answers about pay, tasks and countries from the home page's FAQ. No hourly figure is published
("varies by country and task"). The partner offers for businesses and universities are left out.
No referral link.
"""

from __future__ import annotations

import html
import json
import re

import httpx
from bs4 import BeautifulSoup

from crawler.parsers import make_job

BASE = 'https://www.atlascapture.io'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': 'text/html'}
FACTS = ('Experience', 'Equipment', 'Pay')
SKIP_QUESTION = re.compile(r'legit|safe|invite', re.I)


def read_offer(page: str, home: str, site: dict) -> dict | None:
    soup = BeautifulSoup(page, 'html.parser')
    title = soup.find('h1')
    lines = soup.get_text('\n', strip=True).split('\n')
    facts = [(f, lines[lines.index(f) + 1]) for f in FACTS if f in lines[:-1]]
    if not title or len(facts) < len(FACTS):
        return None
    parts = ['<ul>' + ''.join(f'<li>{html.escape(f)}: {html.escape(v)}</li>' for f, v in facts) + '</ul>']
    for script in BeautifulSoup(home, 'html.parser').find_all('script', type='application/ld+json'):
        data = json.loads(script.string or '{}')
        for q in data.get('mainEntity', []) if data.get('@type') == 'FAQPage' else []:
            if not SKIP_QUESTION.search(q['name']):
                parts.append(f"<h3>{html.escape(q['name'])}</h3><p>{html.escape(q['acceptedAnswer']['text'])}</p>")
    return make_job(
        site['platform'], 'record-at-home', title.get_text(' ', strip=True), f'{BASE}/opportunities',
        location='Remote', employment_type='Freelance', pay_text=dict(facts)['Pay'], description=''.join(parts),
    )


async def crawl(site: dict, stat: dict) -> list[dict]:
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        pages = [await client.get(BASE + path) for path in ('/opportunities', '/')]
    for r in pages:
        r.raise_for_status()
    job = read_offer(pages[0].text, pages[1].text, site)
    if not job:
        raise ValueError('the offer on /opportunities could not be read')
    stat['listed'] = stat['roles'] = 1
    return [job]
