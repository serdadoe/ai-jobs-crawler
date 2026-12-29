"""TransPerfect (DataForce): two public places.

1. dataforcecommunity.transperfect.com/projects: DataForce's paid projects and studies (27 on 29 Dec
   2026), remote or on site. The list gives type, country and city; each project's own page gives the
   description and the pay. A listed project whose page is empty can't be applied to and is left out.
2. transperfect.recruitee.com: TransPerfect's job board (743 jobs on 29 Dec 2026). Nearly all are office,
   translation, SEO or game-testing jobs, so only freelance and contract jobs whose text is about
   training or evaluating AI are kept (6 medical experts on 29 Dec 2026).
The older DataForce board (dataforce.recruitee.com) is closed. No referral link.
"""

from __future__ import annotations

import asyncio
import re

import httpx
from bs4 import BeautifulSoup

from crawler.parsers import make_job, rws_number

COMMUNITY = 'https://dataforcecommunity.transperfect.com'
BOARD = 'https://transperfect.recruitee.com/api/offers/'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)'}
MAX_LIST_PAGES = 20
STAFF = ('fulltime_permanent', 'fulltime_fixed_term', 'internship')
AI_WORK = re.compile(r'\bAI (?:models?|train\w*|evaluat\w*)\b|\btrain\w* (?:the |an? )?AI\b|\bannotat|\bevaluation datasets?\b'
                     r'|\bdata labell?ing\b|\bRLHF\b', re.I)
REFERRAL = re.compile(r'referral|refer (?:a|your|someone)\b|you refer\b|share the registration link', re.I)


def read_list(page: str) -> list[dict]:
    """The cards of one list page: title, path, Type, Country, City."""
    cards = []
    for row in BeautifulSoup(page, 'html.parser').select('.views-row'):
        title, link = row.find('h2'), row.select_one('a[href^="/project/"], a[href^="/study/"]')
        if not title or not link:
            continue
        card = {'title': title.get_text(' ', strip=True), 'path': link['href']}
        for p in row.select('.fieldsorts p'):
            label = p.find('strong')
            if label:
                name = label.extract().get_text(strip=True)
                card[name] = p.get_text(' ', strip=True)
        cards.append(card)
    return cards


def read_pay(article) -> dict:
    """The compensation section: 'You will receive $55 USD for the ... session' -> 55 one-time. Several
    amounts (adults and children, a bonus) are kept as text."""
    heading = next((h for h in article.find_all('h4') if 'compensation' in h.get_text().lower()), None)
    if not heading:
        return {}
    words = []
    for node in heading.find_next_siblings():
        if node.name == 'h4':
            break
        words.append(node.get_text(' ', strip=True))
    text = re.sub(r'\s+', ' ', ' '.join(words)).replace(' ,', ',')
    lines = [s for s in re.split(r'(?<=[.!?])\s+', text) if '$' in s and not re.search(r'exceed', s)]
    amounts = [rws_number(a) for s in lines for a in re.findall(r'\$\s*(\d[\d.,]*)', s)]
    if len(amounts) != 1:
        return {'pay_text': re.sub(r'^You will receive the following compensation[^:]*:\s*', '', lines[0])} if lines else {}
    hourly = re.search(r'hourly|per hour', lines[0], re.I)
    return {'pay_min': None if re.search(r'up to', lines[0], re.I) else amounts[0], 'pay_max': amounts[0],
            'pay_currency': 'USD', 'pay_unit': 'hour' if hourly else 'one-time'}


def read_project(card: dict, page: str, site: dict) -> dict | None:
    """One project page -> a job, or None when the page is still listed but empty."""
    article = BeautifulSoup(page, 'html.parser').find('article')
    if not article:
        return None
    for node in article.select('.field__label, script, style'):
        node.decompose()
    for node in article.find_all(['p', 'li', 'h5', 'h6']):
        if node.parent and REFERRAL.search(node.get_text()):
            node.decompose()
    if not article.get_text(strip=True):
        return None
    setup = 'On-site' if card.get('Type') == 'On Site' else 'Remote'
    country = card.get('Country')
    city = f'<p>In person in {card["City"]}.</p>' if setup == 'On-site' and card.get('City') else ''
    return make_job(
        site['platform'], f"project-{card['path'].rsplit('/', 1)[-1]}", card['title'], COMMUNITY + card['path'],
        location=f'{setup} (eligible: {country})' if country else setup, employment_type='Independent contractor',
        description=city + str(article), **read_pay(article),
    )


def read_offers(offers: list[dict], site: dict) -> list[dict]:
    """The board's freelance and contract jobs that train or evaluate AI."""
    jobs = []
    for o in offers:
        text = f"{o.get('description') or ''}{o.get('requirements') or ''}"
        if o.get('employment_type_code') in STAFF or not AI_WORK.search(f"{o['title']} {BeautifulSoup(text, 'html.parser').get_text(' ')}"):
            continue
        places = o.get('locations') or []
        anywhere = any(re.search(r'worldwide|anywhere', p.get('name') or '', re.I) for p in places)
        countries = [] if anywhere else list(dict.fromkeys(p['country'] for p in places if p.get('country')))
        setup = 'Remote' if o.get('remote') else 'Hybrid' if o.get('hybrid') else 'On-site'
        salary = o.get('salary') or {}
        pay = {}
        if salary.get('period') and salary.get('max'):
            pay = {'pay_min': float(salary['min']) if salary.get('min') else None, 'pay_max': float(salary['max']),
                   'pay_currency': salary.get('currency') or '', 'pay_unit': salary['period']}
        jobs.append(make_job(
            site['platform'], f"offer-{o['id']}", o['title'], o['careers_url'],
            location=f"{setup} (eligible: {', '.join(countries)})" if countries else setup,
            employment_type=o['employment_type_code'].replace('_', ' ').title(), description=text,
            posted_at=(o.get('published_at') or '').replace(' UTC', 'Z').replace(' ', 'T') or None, **pay,
        ))
    return jobs


async def read_community(client: httpx.AsyncClient, site: dict, stat: dict) -> list[dict]:
    cards = {}
    for number in range(MAX_LIST_PAGES):
        r = await client.get(f'{COMMUNITY}/projects', params={'page': number})
        r.raise_for_status()
        found = read_list(r.text)
        if not found:
            break
        cards.update({c['path']: c for c in found})
    stat['listed'] += len(cards)
    if not cards:
        raise ValueError('no projects on the list page')
    jobs = []
    for card in cards.values():
        await asyncio.sleep(0.3)
        try:
            r = await client.get(COMMUNITY + card['path'])
            r.raise_for_status()
        except httpx.HTTPError:  # leave it out, the saved copy stays
            stat['errors'] += 1
            continue
        job = read_project(card, r.text, site)
        if job:
            jobs.append(job)
    return jobs


async def read_board(client: httpx.AsyncClient, site: dict, stat: dict) -> list[dict]:
    r = await client.get(BOARD)
    r.raise_for_status()
    offers = r.json()['offers']
    stat['listed'] += len(offers)
    return read_offers(offers, site)


async def crawl(site: dict, stat: dict) -> list[dict]:
    jobs = []
    stat['listed'] = 0
    async with httpx.AsyncClient(headers=HEADERS, timeout=60, follow_redirects=True) as client:
        for read in (read_community, read_board):  # one place failing must not hide the other
            try:
                jobs += await read(client, site, stat)
            except (httpx.HTTPError, ValueError, KeyError) as error:
                stat['errors'] += 1
                print(f'[{site["platform"]}] {read.__name__} failed: {error}')
    stat['roles'] = len(jobs)
    return jobs
