"""Begun (formerly Ethos): expert opportunities for AI labs.

The only public list is pollen.begun.com/agent/opportunities/featured?limit=5 (the feed behind
"Featured opportunities" on Begun's public pages; the full list needs a login). Each call
returns one fixed opportunity plus four picked at random from the whole pool (about 200 in
Dec 2026), so the crawler calls it repeatedly at a polite pace until STOP_AFTER calls in a
row bring nothing new. The feed already holds the full title (pay in brackets) and
description, so no opportunity page is fetched.
"""

from __future__ import annotations

import asyncio
import html
import re

import httpx

from crawler.parsers import make_job

FEED = 'https://pollen.begun.com/agent/opportunities/featured'
PAGE = 'https://app.begun.com/opportunities/{slug}'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': 'application/json'}
MAX_CALLS = 450
STOP_AFTER = 60   # calls in a row with nothing new
PAUSE = 0.35      # seconds between calls
PREFIX = re.compile(r'^\s*Expert Opportunity\s*[-–:]\s*', re.I)
BRACKET = re.compile(r'\s*\(([^()]*\$[^()]*)\)\s*$')
SUBTITLE = re.compile(r'^\s*\(?([^()]*\$[^()]*)\)?\s*$')
BR = re.compile(r'<br\s*/?>', re.I)
HEADING = re.compile(r'^#{1,6}\s+(.+?)\s*#*$')
BOLD = re.compile(r'\*\*(.+?)\*\*')
BULLETS = ('- ', '• ', '* ')
HOURLY = re.compile(r'\$\s?([\d,]+(?:\.\d+)?)\s*(?:[–-]\s*\$?\s?([\d,]+(?:\.\d+)?))?\s*/\s*(?:hr|hour)\b', re.I)


def _description(text: str) -> str:
    """Begun's description as simple HTML. Up to Dec 2026 it was plain text (blank lines, "- " bullets);
    by 17 Dec 2026 it also has <br> line breaks and Markdown (**bold**, ### headings)."""
    text = BR.sub('\n\n', text or '')
    parts = []
    for block in re.split(r'\n\s*\n', text):
        lines = [l.strip() for l in block.strip().splitlines() if l.strip()]
        if not lines:
            continue
        if len(lines) == 1 and not HEADING.match(lines[0]) and len(lines[0]) < 60 \
                and not lines[0].startswith(BULLETS) and '**' not in lines[0] and ':' not in lines[0] \
                and not lines[0].endswith(('.', '!', '?')):
            parts.append(f'<h3>{_inline(lines[0])}</h3>')
            continue
        para: list[str] = []
        items: list[str] = []

        def flush() -> None:
            if para:
                parts.append('<p>' + _inline(' '.join(para)) + '</p>')
                para.clear()
            if items:
                parts.append('<ul>' + ''.join(f'<li>{_inline(i)}</li>' for i in items) + '</ul>')
                items.clear()

        for line in lines:
            heading = HEADING.match(line)
            if heading:
                flush()
                parts.append(f'<h3>{_inline(heading.group(1))}</h3>')
            elif line.startswith(BULLETS):
                if para:
                    flush()
                items.append(line[2:].strip())
            else:
                if items:
                    flush()
                para.append(line)
        flush()
    return ''.join(parts)


def _inline(text: str) -> str:
    """Escaped text with Markdown **bold** as <strong>."""
    return BOLD.sub(r'<strong>\1</strong>', html.escape(text))


def _pay_text(o: dict) -> str:
    """Pay in brackets: in public_subtitle by 17 Dec 2026, at the end of public_name/title before."""
    found = SUBTITLE.match(str(o.get('public_subtitle') or ''))
    for value in (o.get('public_name'), o.get('title')):
        found = found or BRACKET.search(str(value or '').strip())
    if found:
        return found.group(1).strip()
    return ''


def to_job(o: dict, site: dict) -> dict | None:
    if not o.get('id') or not o.get('title') or not o.get('page_slug'):
        return None
    full = str(o.get('public_name') or o['title']).strip()
    pay_text = _pay_text(o)
    title = PREFIX.sub('', BRACKET.sub('', full)).strip() or full
    found = HOURLY.search(pay_text) or HOURLY.search(o.get('description') or '')
    low = float(found.group(1).replace(',', '')) if found else None
    high = float(found.group(2).replace(',', '')) if found and found.group(2) else low
    return make_job(
        site['platform'], o['id'], title, PAGE.format(slug=o['page_slug']),
        location='Remote',
        employment_type='Contract',
        pay_text=pay_text,
        pay_min=low, pay_max=high,
        pay_currency='USD' if low else '',
        pay_unit='hour' if low else '',
        description=_description(o.get('description') or ''),
    )


async def crawl(site: dict, stat: dict) -> list[dict]:
    seen: dict[str, dict] = {}
    calls = quiet = 0
    async with httpx.AsyncClient(headers=HEADERS, timeout=30) as client:
        while calls < MAX_CALLS and quiet < STOP_AFTER:
            calls += 1
            try:
                r = await client.get(FEED, params={'limit': 5})
            except httpx.HTTPError:
                stat['errors'] += 1
                await asyncio.sleep(3)
                continue
            if r.status_code in (401, 403):
                stat['blocked'] = True
                stat['errors'] += 1
                break
            if r.status_code == 429:
                await asyncio.sleep(10)
                continue
            if r.status_code != 200:
                stat['errors'] += 1
                if stat['errors'] > 20:
                    break
                await asyncio.sleep(2)
                continue
            new = 0
            for o in r.json() or []:
                if isinstance(o, dict) and o.get('id') and o['id'] not in seen:
                    seen[o['id']] = o
                    new += 1
            quiet = 0 if new else quiet + 1
            await asyncio.sleep(PAUSE)
    stat['listed'] = calls
    stat['roles'] = len(seen)
    return [j for j in (to_job(o, site) for o in seen.values()) if j]
