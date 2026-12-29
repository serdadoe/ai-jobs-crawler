"""Appen: appenexperts.com (Appen Experts, the expert network that replaced CrowdGen / Appen Connect).

Appen's own task list sits behind a login (experts.appen.com), and its Greenhouse board
(job-boards.anz.greenhouse.io/appen) holds only staff roles. The public openings are two kinds of
page on appenexperts.com, and one call to the site's public WordPress API returns them all:
- expert pages ("Legal Experts"): standing roles that take applications all the time, with a top
  hourly rate ("Rate up to $160 / hr"), who they look for and what the work is;
- project pages ("Project Butterwort - Speech Quality Rater (MS-MY)"): one paid project for one
  language and country, often written in that language. The home page does not link to them.
They are told apart by their layout, so a new expert or project page is picked up by itself.

Left out: the "refer a friend" pages (another layout), pages Appen has not finished ("Earn [PAY
RATE]"), and an older page of a project that was posted again for the same language and country.

The home page's region-gate script names the only countries that cannot join as an expert
(var BLOCK=['KE',...]) and the expert pages it knows (var EXPERT=[...]); one of those that can't
be read counts as an error.
"""

from __future__ import annotations

import html
import re

import httpx
from bs4 import BeautifulSoup

from crawler.parsers import COUNTRY_NAMES, make_job, rws_number

BASE = 'https://appenexperts.com'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CodavibeJobsBot/1.0; +https://serdadoe.github.io/codavibe-jobs/)',
           'Accept': '*/*'}
API = BASE + '/wp-json/wp/v2/pages'
BLOCK_NAMES = {'KE': 'Kenya', 'VE': 'Venezuela', 'MM': 'Myanmar', 'TZ': 'Tanzania', 'NG': 'Nigeria'}

LANGUAGES = {
    'AR': 'Arabic', 'BN': 'Bengali', 'CS': 'Czech', 'DA': 'Danish', 'DE': 'German', 'EL': 'Greek', 'EN': 'English',
    'ES': 'Spanish', 'FI': 'Finnish', 'FIL': 'Filipino', 'FR': 'French', 'GU': 'Gujarati', 'HE': 'Hebrew', 'HI': 'Hindi',
    'HU': 'Hungarian', 'ID': 'Indonesian', 'IT': 'Italian', 'JA': 'Japanese', 'JV': 'Javanese', 'KN': 'Kannada',
    'KO': 'Korean', 'ML': 'Malayalam', 'MR': 'Marathi', 'MS': 'Malay', 'NB': 'Norwegian', 'NL': 'Dutch', 'NO': 'Norwegian',
    'PA': 'Punjabi', 'PL': 'Polish', 'PT': 'Portuguese', 'RO': 'Romanian', 'RU': 'Russian', 'SU': 'Sundanese',
    'SV': 'Swedish', 'TA': 'Tamil', 'TE': 'Telugu', 'TH': 'Thai', 'TL': 'Tagalog', 'TR': 'Turkish', 'UK': 'Ukrainian',
    'UR': 'Urdu', 'VI': 'Vietnamese', 'WUU': 'Shanghainese', 'YUE': 'Cantonese', 'ZH': 'Chinese',
}
# "Project Morava – Voice Recording Specialist (VI-US 🇺🇸)": a flag means language-country; "(KO-ZH)" is two languages.
PROJECT_TITLE = re.compile(r'Project (.+?) [–-] (.+?) \(([A-Z]{2,3})-([A-Z]{2,3})\s*([\U0001F1E6-\U0001F1FF]{2})?\)')
AMOUNT = re.compile(r'(?:(?<![A-Z])(?:US)?\$|USD\s*\$?)\s*(\d[\d.,]*)|(\d[\d.,]*)\s*(?:USD|美元)')
# The pay line is in the page's language. A line with none of these words is kept as text.
HOURLY = re.compile(r'hour(?! session)|por hora|giờ|小时|stunde|heure|sejam|per jam|ಗಂಟೆಗೆ|மணிக்கு|గంటకు', re.I)
ONCE = re.compile(r'session|проект|dự án|økt', re.I)
UP_TO = re.compile(r'up to|tới|最高|bis zu|jusqu|hasta|até|sehingga|hingga|ವರೆಗೆ|வரை|వరకు', re.I)


def js_list(page: str, name: str) -> list[str]:
    m = re.search(r'var\s+' + name + r'\s*=\s*\[([^\]]*)\]', page)
    return re.findall(r"'([^']+)'", m.group(1)) if m else []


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
    return {'slug': slug, 'title': name, 'description': ''.join(parts), 'pay': pay}


def project_pay(line: str) -> dict:
    """'Earn up to USD $18.91 (about S$23) per hour' -> at most 18.91 USD an hour."""
    figures = [rws_number(a or b) for a, b in AMOUNT.findall(line)]
    unit = 'hour' if HOURLY.search(line) else 'one-time' if ONCE.search(line) else ''
    if not figures or not unit:
        return {'pay_text': line}
    return {'pay_min': None if UP_TO.search(line) else figures[0], 'pay_max': figures[-1], 'pay_currency': 'USD', 'pay_unit': unit}


def read_project(title: str, page: str) -> dict | None:
    """One project page: English title, where to live, pay, and its text as Appen wrote it."""
    soup = BeautifulSoup(page, 'html.parser')
    m = PROJECT_TITLE.search(title)
    pay_line = soup.select_one('.cg-pay-tag')
    if not m or not pay_line:
        return None
    project, role, language, second, flag = m.groups()
    language = LANGUAGES.get(language, language)
    country = COUNTRY_NAMES.get(second, second) if flag else ''
    in_person = 'in-person' in role.lower()
    if in_person:
        name, lead = f'{project} (in person)', f'In person, in {country or "one city"}.'
    else:
        if not flag:
            language += ' to ' + LANGUAGES.get(second, second)
        name = f'{role} - {language} (Project {project})'
        lead = f'Language: {language}.' + (f' For people living in {country}.' if country else '')
    parts = [f'<p>{html.escape(lead)}</p>']
    lede = soup.select_one('.cg-lede')
    if lede:
        parts.append(f'<p>{html.escape(lede.get_text(" ", strip=True))}</p>')
    for block in soup.select('.cg-info-block'):
        label = block.select_one('.cg-info-label')
        parts.append((f'<h3>{html.escape(label.get_text(" ", strip=True))}</h3>' if label else '') + '<ul>'
                     + ''.join(f'<li>{html.escape(li.get_text(" ", strip=True))}</li>' for li in block.select('li')) + '</ul>')
    setup = 'On-site' if in_person else 'Remote'
    return {'title': name, 'location': f'{setup} (eligible: {country})' if country else setup, 'description': ''.join(parts),
            'pay': project_pay(pay_line.get_text(' ', strip=True)),
            'same': (project.split()[0], role, country, '' if in_person else language)}


def read_pages(pages: list[dict], blocked: list[str], experts: list[str], site: dict, stat: dict) -> list[dict]:
    """Every expert and project page of the WordPress list (newest first) as a job."""
    jobs, seen, read = [], set(), set()
    # English first, so a study described in two languages keeps its English page
    for p in sorted(pages, key=lambda p: '(EN-' not in p['title']['rendered']):
        slug, title, page = p['slug'], html.unescape(p['title']['rendered']), p['content']['rendered']
        kind = 'project' if 'cg-info-block' in page else 'expert' if 'cg-seccard' in page else ''
        if not kind or '[PAY RATE]' in page:
            continue
        stat['listed'] += 1
        info = read_project(title, page) if kind == 'project' else read_expert(slug, page)
        if not info:  # leave it out, the saved copy stays
            stat['errors'] += 1
            continue
        if kind == 'project':
            if info['same'] in seen:
                continue
            seen.add(info['same'])
        else:
            read.add(slug)
            based = re.search(r'Based in ([^·<]+)', info['description'])
            info['title'] = title  # "Software Engineers (India)"; the page itself only says "Software Engineers"
            info['location'] = f'Remote (eligible: {based.group(1).strip()})' if based else 'Remote'
            if blocked and not based:
                names = [BLOCK_NAMES.get(c) or COUNTRY_NAMES.get(c, c) for c in blocked]
                info['description'] += ('<p>Open in every country except ' + html.escape(', '.join(names))
                                        + '. You apply once and are invited when a project in this field opens.</p>')
        jobs.append(make_job(
            site['platform'], f'{kind}-{slug}', info['title'], p['link'], location=info['location'],
            employment_type='Independent contractor', description=info['description'], posted_at=p['date_gmt'] + 'Z',
            **info['pay'],
        ))
    stat['errors'] += len(set(experts) - read)
    stat['roles'] = len(jobs)
    return jobs


async def crawl(site: dict, stat: dict) -> list[dict]:
    stat['listed'] = 0
    async with httpx.AsyncClient(headers=HEADERS, timeout=60, follow_redirects=True) as client:
        home = await client.get(BASE + '/')
        home.raise_for_status()
        pages, number, last = [], 1, 1
        while number <= last:
            r = await client.get(API, params={'per_page': 100, 'page': number, 'parent': 0,
                                              '_fields': 'slug,link,title,date_gmt,content'})
            r.raise_for_status()
            pages += r.json()
            last = int(r.headers.get('x-wp-totalpages') or 1)
            number += 1
    return read_pages(pages, js_list(home.text, 'BLOCK'), js_list(home.text, 'EXPERT'), site, stat)
