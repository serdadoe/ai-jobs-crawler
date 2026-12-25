"""Appen: appenexperts.com (Appen Experts, the expert network that replaced CrowdGen / Appen Connect).

Appen's own crowd projects sit behind a login (experts.appen.com), and its Greenhouse board
(job-boards.anz.greenhouse.io/appen) holds only staff roles. The public openings are the expert
pages on appenexperts.com (8 on 19 Dec 2026: accounting, FP&A, healthcare administration,
investment, legal, linguists, medical clinicians, software engineers). Each takes applications
all the time, like rustLabs' field pages, and gives a top hourly rate ("Rate up to $160 / hr"),
who they look for and what the work is. They are listed as standing roles.

The list of expert pages is read from the site's region-gate script (var EXPERT=[...]), with the
home page's links as a fallback. The same script names the only countries that cannot apply
(var BLOCK=['KE',...]); everyone else can, so the location stays "Remote" and the blocked
countries are named in the description. The pages are WordPress, server-rendered.
"""

from __future__ import annotations

import asyncio
import html
import re

import httpx
from bs4 import BeautifulSoup

from crawler.parsers import COUNTRY_NAMES, make_job, rws_number

BASE = 'https://appenexperts.com'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': 'text/html'}
SKIP = {'faq', 'help', 'feed', 'wp-json', 'terms-of-service', 'data-processing-addendum', 'code-of-ethics'}
BLOCK_NAMES = {'KE': 'Kenya', 'VE': 'Venezuela', 'MM': 'Myanmar', 'TZ': 'Tanzania', 'NG': 'Nigeria'}


def js_list(page: str, name: str) -> list[str]:
    m = re.search(r'var\s+' + name + r'\s*=\s*\[([^\]]*)\]', page)
    return re.findall(r"'([^']+)'", m.group(1)) if m else []


def expert_slugs(page: str) -> list[str]:
    """The expert page slugs: the region-gate list, else the home page's one-level links."""
    slugs = js_list(page, 'EXPERT')
    if not slugs:
        for slug in re.findall(r'href="https://appenexperts\.com/([a-z0-9-]+)/"', page):
            if slug not in SKIP and slug not in slugs:
                slugs.append(slug)
    return slugs


def read_expert(slug: str, page: str) -> dict | None:
    """One expert page: name, headline, summary, top rate, apply link and the "Who we're looking
    for" / "What you'd actually do" sections."""
    soup = BeautifulSoup(page, 'html.parser')
    hero = soup.select_one('section.cg-hero')
    if not hero:
        return None
    eyebrow = hero.select_one('.cg-eyebrow')
    name = eyebrow.get_text(' ', strip=True) if eyebrow else slug.replace('-', ' ').title()
    parts = []
    for selector, tag in (('h1', 'b'), ('.cg-lede', '')):
        node = hero.select_one(selector)
        if node:
            words = html.escape(node.get_text(' ', strip=True))
            parts.append(f'<p><b>{words}</b></p>' if tag else f'<p>{words}</p>')
    chips = [c.get_text(' ', strip=True) for c in hero.select('.cg-herochips span')]
    if chips:
        parts.append('<p>' + html.escape(' · '.join(c for c in chips if c)) + '</p>')
    for card in soup.select('.cg-seccard'):
        heading = card.find('h2')
        items = []
        for li in card.select('li'):
            for marker in li.select('.cg-ck, .n'):
                marker.decompose()
            item = li.get_text(' ', strip=True)
            if item:
                items.append(re.sub(r'\s+([.,:;])', r'\1', item))
        if heading and items:
            parts.append(f'<h3>{html.escape(heading.get_text(" ", strip=True).rstrip("."))}</h3><ul>'
                         + ''.join(f'<li>{html.escape(i)}</li>' for i in items) + '</ul>')
        need = card.select_one('.cg-need')
        if need:
            parts.append(f'<p>{html.escape(need.get_text(" ", strip=True))}</p>')
    pay = {}
    rate = hero.select_one('.rate') or soup.select_one('.cg-action .rate')
    m = re.search(r'([$\u20ac\u00a3])\s*([\d.,]+)\s*/\s*(?:hr|hour)', rate.get_text(' ', strip=True)) if rate else None
    if m:
        pay = {'pay_max': rws_number(m.group(2)), 'pay_currency': {'$': 'USD', '\u20ac': 'EUR', '\u00a3': 'GBP'}[m.group(1)],
               'pay_unit': 'hour'}
    disc = soup.select_one('.cg-action .disc')
    if disc:
        parts.append(f'<p>{html.escape(disc.get_text(" ", strip=True))}</p>')
    modified = soup.find('meta', attrs={'property': 'article:modified_time'})
    return {'slug': slug, 'title': name, 'description': ''.join(parts), 'pay': pay,
            'modified': modified.get('content') if modified else None}


async def crawl(site: dict, stat: dict) -> list[dict]:
    jobs = []
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        r = await client.get(BASE + '/')
        r.raise_for_status()
        slugs = expert_slugs(r.text)
        blocked = js_list(r.text, 'BLOCK')
        stat['listed'] = len(slugs)
        for slug in slugs:
            await asyncio.sleep(0.3)
            try:
                resp = await client.get(f'{BASE}/{slug}/')
                info = read_expert(slug, resp.text) if resp.status_code == 200 else None
            except httpx.HTTPError:
                info = None
            if not info:  # leave it out, the saved copy stays
                stat['errors'] += 1
                continue
            blocked = js_list(resp.text, 'BLOCK') or blocked
            description = info['description']
            if blocked:
                names = [BLOCK_NAMES.get(c) or COUNTRY_NAMES.get(c, c) for c in blocked]
                description += ('<p>Open in every country except ' + html.escape(', '.join(names))
                                + '. You apply once and are invited when a project in this field opens.</p>')
            jobs.append(make_job(
                site['platform'], f'expert-{slug}', info['title'], f'{BASE}/{slug}/',
                location='Remote', employment_type='Independent contractor', description=description,
                posted_at=info['modified'], **info['pay'],
            ))
    stat['roles'] = len(jobs)
    return jobs
