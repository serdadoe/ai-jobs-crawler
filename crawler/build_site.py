"""Turn output/jobs.json (the crawl result) into the website's data file.

Runs in GitHub Actions right after the crawl and writes site/data/jobs.json.
For each job it adds what the site filters on: a field (from the title), who
can apply (from the location and title), a short excerpt and a few flags.
Only an excerpt of each description is published; the full text stays on the
platform's own page.

Usage:  python -m crawler.build_site [--source output/jobs.json] [--target site/data/jobs.json]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXCERPT_CHARS = 320

# First match wins, checked against the lower-cased title.
FIELDS: list[tuple[str, str]] = [
    ('generalist', r'no (prior )?experience|generalist'),
    ('coding', r'software|engineer|developer|python|java\b|javascript|typescript|\bcode\b|coding|programm|terminal'
               r'|infrastructure|security|\bcve\b|\bgpu\b|kernel|machine learning|\bml\b|data scien|technical|devops'
               r'|backend|front-?end|full.?stack|\bsql\b|\bait\b|web dev|open source'),
    ('law', r'\blaw\b|legal|lawyer|attorney|litigation|compliance|contract|paralegal'),
    ('finance', r'financ|credit|invest|accounting|accountant|payroll|\btax|actuar|trader|trading|banking|retirement'
                r'|equity|lease|deal desk|revenue|insurance|economist'),
    ('stem', r'physic|chemi|biolog|\bmath|science|scientist|research|medical|medicine|health|clinical|doctor|nurs'
             r'|pharma|quantum|astro|geospatial|genetic|neuro|antibiot|dermatolog|chip design'),
    ('audio', r'audio|voice|music|transcri|caption|speech|podcast|sound|singer'),
    ('languages', r'language|translat|locali[sz]|linguist|native|dialect|speakers|bilingual|multilingual|english'
                  r'|arabic|korean|japanese|chinese|mandarin|cantonese|spanish|french|german|hindi|indonesian|bahasa'
                  r'|portuguese|italian|dutch|danish|swedish|thai|vietnamese|tagalog|afrikaans'),
    ('design', r'design|\b3d\b|render|artist|\bart\b|animation|video|image|photo|illustrat|architect|interior|game'),
]

# Country codes the site's "I live in" menu offers, and the words that mean them.
COUNTRY_WORDS: dict[str, list[str]] = {
    'ID': ['indonesia'],
    'MY': ['malaysia'],
    'PH': ['philippines'],
    'VN': ['vietnam', 'viet nam'],
    'TH': ['thailand'],
    'SG': ['singapore'],
    'IN': ['india'],
    'GB': ['united kingdom', 'uk', 'england', 'great britain', 'gb'],
    'US': ['united states', 'usa', 'us', 'u.s.', 'u.s', 'america', 'united states of america'],
}
REGION_WORDS: dict[str, list[str]] = {
    'southeast asia': ['ID', 'MY', 'PH', 'VN', 'TH', 'SG'],
    'sea': ['ID', 'MY', 'PH', 'VN', 'TH', 'SG'],
    'asean': ['ID', 'MY', 'PH', 'VN', 'TH', 'SG'],
    'asia': ['ID', 'MY', 'PH', 'VN', 'TH', 'SG', 'IN'],
    'apac': ['ID', 'MY', 'PH', 'VN', 'TH', 'SG', 'IN'],
}
ANYWHERE = re.compile(r'world\s*-?\s*wide|global|anywhere|all countries', re.I)
NOT_A_PLACE = {'remote', 'hybrid', 'onsite', 'on-site', 'on site', 'eligible', 'only', 'and', ''}


def word_to_codes(word: str) -> list[str]:
    w = word.strip().lower().strip('.')
    if w in REGION_WORDS:
        return REGION_WORDS[w]
    return [code for code, words in COUNTRY_WORDS.items() if w in words]


def who_can_apply(location: str, title: str) -> dict:
    """{'anywhere': bool, 'countries': [codes], 'restricted_to': [labels as written]}"""
    text = location or ''
    if ANYWHERE.search(text):
        return {'anywhere': True, 'countries': [], 'restricted_to': []}
    eligible = re.search(r'eligible:\s*([^)]*)', text, re.I)
    places = eligible.group(1) if eligible else text
    labels = [p.strip() for p in re.split(r'[,;/|()\[\]]|\s-\s|\s–\s', places)]
    labels = [p for p in labels if p and p.lower() not in NOT_A_PLACE]
    # Titles such as "(US Only)" or "Dermatology (USA)" restrict too.
    for group in re.findall(r'[(\[]([^)\]]+)[)\]]', title or ''):
        cleaned = re.sub(r'\bonly\b', '', group, flags=re.I).strip()
        if word_to_codes(cleaned):
            labels.append(cleaned)
    codes: list[str] = []
    for label in labels:
        for code in word_to_codes(label):
            if code not in codes:
                codes.append(code)
    seen, unique = set(), []
    for label in labels:
        if label.lower() not in seen:
            seen.add(label.lower())
            unique.append(label)
    return {'anywhere': False, 'countries': codes, 'restricted_to': unique}


def field_of(title: str) -> str:
    t = (title or '').lower()
    for key, pattern in FIELDS:
        if re.search(pattern, t):
            return key
    return 'other'


def excerpt_of(description: str) -> str:
    text = re.sub(r'[*_#`>]+', '', description or '')
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) <= EXCERPT_CHARS:
        return text
    cut = text[:EXCERPT_CHARS].rsplit(' ', 1)[0].rstrip(',.;:')
    return cut + '…'


def iso_utc(value: str | None) -> str | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z')


def site_job(job: dict) -> dict:
    where = who_can_apply(job.get('location', ''), job.get('title', ''))
    unit = job.get('pay_unit') or ''
    return {
        'id': job['job_key'],
        'platform': job.get('platform', ''),
        'title': job.get('title', ''),
        'url': job.get('url', ''),
        'ref': job.get('referral_url') or None,
        'location': job.get('location', ''),
        'type': job.get('employment_type', ''),
        'pay_min': job.get('pay_min'),
        'pay_max': job.get('pay_max'),
        'currency': job.get('pay_currency', ''),
        'unit': unit if unit in ('hour', 'task', 'one-time') else '',
        'pay_text': job.get('pay_text', ''),
        'pay_hidden': job.get('site') == 'meridial-marketplace' and job.get('pay_min') is None,
        'posted': iso_utc(job.get('posted_at')),
        'field': field_of(job.get('title', '')),
        'no_exp': bool(re.search(r'no (prior )?experience', (job.get('title') or '').lower())),
        'excerpt': excerpt_of(job.get('description', '')),
        **where,
    }


def build(source: Path, target: Path) -> int:
    if not source.exists():
        print(f'{source} not found: nothing to build.')
        return 1
    crawl = json.loads(source.read_text(encoding='utf-8'))
    jobs = [site_job(j) for j in crawl.get('jobs', []) if j.get('title') and j.get('url')]
    if not jobs:
        print('No jobs in this crawl: keeping the previous site.')
        return 1
    run = crawl.get('run', {})
    data = {
        'generated_at': datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
        'checked_at': iso_utc(run.get('finished_at')),
        'total': len(jobs),
        'jobs': jobs,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(f'Wrote {len(jobs)} jobs to {target} ({target.stat().st_size // 1024} KB)')
    stamp_pages(target.parent.parent, data['generated_at'])
    return 0


def stamp_pages(site_dir: Path, generated_at: str) -> None:
    """Give style.css/app.js/i18n.js/config.js links a new ?v= on every deploy,
    so browsers fetch the new files instead of a cached copy."""
    stamp = re.sub(r'\D', '', generated_at)[:12]
    for page in site_dir.glob('*.html'):
        html = page.read_text(encoding='utf-8')
        page.write_text(re.sub(r'\?v=[^"]*"', f'?v={stamp}"', html), encoding='utf-8')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source', default=str(ROOT / 'output' / 'jobs.json'))
    parser.add_argument('--target', default=str(ROOT / 'site' / 'data' / 'jobs.json'))
    args = parser.parse_args()
    return build(Path(args.source), Path(args.target))


if __name__ == '__main__':
    sys.exit(main())
