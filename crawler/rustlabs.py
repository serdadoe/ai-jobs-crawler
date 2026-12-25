"""rustLabs (RustLabs AI): experts.rustlabs.ai.

rustLabs has no job board. Its home page lists the roles that are staffing now as cards under
"Open Roles" (one on 19 Dec 2026: first-person worksite video, apply?role=worksite-video), and
six field pages (/fields/software, ml, science, finance, medical, legal) that take applications
all the time and invite experts when a project in the field opens. Both are listed: each open
role card, and each field as a standing role. Pay is stated only site-wide ("$20 to $100 an
hour or more, depending on the field"), so the field roles carry that range and the role cards
carry none. All pages are server-rendered. No referral link yet (the site has referral terms).
"""

from __future__ import annotations

import asyncio
import html
import re

import httpx

from crawler.parsers import make_job

BASE = 'https://experts.rustlabs.ai'
FIELDS = ('software', 'ml', 'science', 'finance', 'medical', 'legal')
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': 'text/html'}
CARD = re.compile(r'<article[^>]*class="[^"]*p-rolecard[^"]*"[^>]*>(.*?)</article>', re.S)
FIELD_PAY = {'pay_min': 20.0, 'pay_max': 100.0, 'pay_currency': 'USD', 'pay_unit': 'hour'}


def text(fragment: str) -> str:
    return html.unescape(re.sub(r'<[^>]+>', '', fragment or '')).strip()


def read_cards(page: str) -> list[dict]:
    """The "Open Roles" cards on the home page."""
    cards = []
    for inner in CARD.findall(page):
        title = re.search(r'<h3[^>]*>(.*?)</h3>', inner, re.S)
        link = re.search(r'href="([^"]*role=([a-z0-9_-]+)[^"]*)"', inner)
        if not title or not link:
            continue
        terms = re.search(r'<p[^>]*class="[^"]*p-rolecard-terms[^"]*"[^>]*>(.*?)</p>', inner, re.S)
        tags = [text(t) for t in re.findall(r'<span[^>]*class="[^"]*p-tag[^"]*"[^>]*>(.*?)</span>', inner, re.S)]
        cards.append({
            'slug': link.group(2), 'title': text(title.group(1)),
            'url': BASE + html.unescape(link.group(1)) if link.group(1).startswith('/') else html.unescape(link.group(1)),
            'terms': text(terms.group(1)) if terms else '', 'tags': [t for t in tags if t],
        })
    return cards


def read_field(field: str, page: str) -> dict | None:
    """A /fields/<field> page: the title, the summary and the "What you would do" / "Who we look for" lists."""
    title = re.search(r'<title>(.*?)</title>', page, re.S)
    if not title:
        return None
    name = text(title.group(1)).split(' | ')[0].strip()
    hero = re.search(r'<header class="p-about-hero">(.*?)</header>', page, re.S)
    summary = re.search(r'<p class="p-sub"[^>]*>(.*?)</p>', hero.group(1) if hero else page, re.S)
    parts = [f'<p>{html.escape(text(summary.group(1)))}</p>'] if summary else []
    card = re.search(r'<article[^>]*p-domcard[^>]*>(.*?)</article>', page, re.S)
    if card:
        for label, items in re.findall(r'<p class="p-domcard-label">(.*?)</p>\s*<ul[^>]*>(.*?)</ul>', card.group(1), re.S):
            lis = [text(li) for li in re.findall(r'<li[^>]*>(.*?)</li>', items, re.S)]
            parts.append(f'<h3>{html.escape(text(label))}</h3><ul>'
                         + ''.join(f'<li>{html.escape(li)}</li>' for li in lis if li) + '</ul>')
    parts.append('<p>Pay: $20 to $100 an hour or more, depending on the field and depth of the work; '
                  'each project states its rate. You apply once in the field and are invited when a project opens.</p>')
    return {'field': field, 'title': name, 'description': ''.join(parts)}


async def crawl(site: dict, stat: dict) -> list[dict]:
    jobs = []
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        r = await client.get(BASE + '/')
        r.raise_for_status()
        cards = read_cards(r.text)
        for card in cards:
            description = f"<p>{html.escape(card['terms'])}</p>"
            if card['tags']:
                description += '<p>' + html.escape(' · '.join(card['tags'])) + '</p>'
            jobs.append(make_job(
                site['platform'], f"role-{card['slug']}", card['title'], card['url'],
                location='Remote', employment_type='Contract', description=description,
            ))
        fields = 0
        for field in FIELDS:
            await asyncio.sleep(0.3)
            try:
                resp = await client.get(f'{BASE}/fields/{field}')
                info = read_field(field, resp.text) if resp.status_code == 200 else None
            except httpx.HTTPError:
                info = None
            if not info:  # leave it out, the saved copy stays
                stat['errors'] += 1
                continue
            fields += 1
            jobs.append(make_job(
                site['platform'], f'field-{field}', info['title'], f'{BASE}/fields/{field}',
                location='Remote', employment_type='Freelance', description=info['description'], **FIELD_PAY,
            ))
    stat['listed'] = len(cards) + fields
    stat['roles'] = len(jobs)
    return jobs
