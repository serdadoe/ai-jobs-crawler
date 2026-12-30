"""Config-driven job crawler built on Crawlee for Python.

Reads sites.json, crawls every enabled site, writes output/jobs.json and,
when N8N_WEBHOOK_URL is set, posts the results to n8n.

Four modes, one per kind of site:
  json     the site (or its ATS) has a JSON endpoint      -> HttpCrawler
  sitemap  sitemap.xml lists job pages that carry a schema.org JobPosting -> HttpCrawler
  html     job pages are plain server-rendered HTML       -> BeautifulSoupCrawler
  browser  job pages only appear after JavaScript runs    -> PlaywrightCrawler

Groups: each site has a "group" from 1 to 8 in sites.json. n8n starts the workflow
for one group an hour (group 1 at 00:17, 08:17 and 16:17 UTC, group 2 an hour
later, and so on), so every site is crawled 3 times a day ("daily": true sites only in
the group's first slot). A site without a group
is placed in the group with the fewest sites (an empty group first, the lowest
number on a tie), in the order the sites appear in sites.json. Switched-off sites
that have a group keep their place.

Usage:
  python -m crawler.main                     # all enabled sites
  python -m crawler.main --group 3           # only the enabled sites in group 3
  python -m crawler.main --site mercor
  python -m crawler.main --show-groups       # print which sites are in which group
  python -m crawler.main --dry-run           # never post to n8n
  python -m crawler.main --needs-browser     # prints true/false (used by the workflow)
"""

from __future__ import annotations

import argparse
import asyncio
import html
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from crawlee import ConcurrencySettings, Glob, Request
from crawlee.crawlers import (
    BeautifulSoupCrawler,
    BeautifulSoupCrawlingContext,
    HttpCrawler,
    HttpCrawlingContext,
)
from crawlee.storages import RequestQueue

from crawler.parsers import DETAIL_PARSERS, JSON_PARSERS, PAGE_PARSERS, UPLOAD_PARSERS, clean_text, make_job, parse_jobposting_page
from crawler.sender import send_to_n8n

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / 'output' / 'jobs.json'

# Be polite: at most 2 requests at once and 30 a minute per crawler.
POLITE = ConcurrencySettings(min_concurrency=1, desired_concurrency=1, max_concurrency=2, max_tasks_per_minute=30)

SITES: dict[str, dict] = {}
JOBS: list[dict] = []
SEEN_KEYS: set[str] = set()
STATS: dict[str, dict] = {}


# ---------- helpers ----------

def load_dotenv(path: Path) -> None:
    """Read KEY=VALUE lines from .env for local runs (GitHub uses repository secrets)."""
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


GROUPS = 8


def assign_groups(sites: list[dict]) -> None:
    """Give every enabled site without a valid "group" one: the group with the fewest
    sites, so empty groups fill first (lowest number on a tie). A switched-off site that
    has a group (micro1) keeps holding its place."""
    counts = {g: 0 for g in range(1, GROUPS + 1)}
    for s in sites:
        if s.get('group') in counts:
            counts[s['group']] += 1
    for s in sites:
        if s.get('group') not in counts and s.get('enabled', True):
            g = min(counts, key=lambda k: (counts[k], k))
            s['group'] = g
            counts[g] += 1


def load_sites(config_path: Path, only: str | None, group: int | None = None) -> dict[str, dict]:
    sites = json.loads(config_path.read_text(encoding='utf-8'))['sites']
    assign_groups(sites)
    if only:
        chosen = {s['name']: s for s in sites if s['name'] == only}
        if not chosen:
            sys.exit(f'No site named "{only}" in {config_path.name}')
        return chosen
    hour = datetime.now(timezone.utc).hour
    chosen = {}
    for s in sites:
        if not s.get('enabled', True) or (group is not None and s.get('group') != group):
            continue
        # "daily": true -> in scheduled (group) runs, only one slot of the day: "daily_hour"
        # (UTC) if set, else the group's first slot (group 6: 05:17), with an hour's slack for
        # runs that start late. DataAnnotation 05:17, Begun 13:17 (both group 6).
        if group is not None and s.get('daily'):
            due = s.get('daily_hour', group - 1)
            if hour not in (due, (due + 1) % 24):
                continue
        chosen[s['name']] = s
    return chosen


def show_groups(config_path: Path) -> None:
    sites = json.loads(config_path.read_text(encoding='utf-8'))['sites']
    assign_groups(sites)
    for g in range(1, GROUPS + 1):
        hours = ', '.join(f'{h:02d}:17' for h in range(g - 1, 24, GROUPS))
        names = [s['name'] + ('' if s.get('enabled', True) else ' (off)') for s in sites if s.get('group') == g]
        print(f'Group {g} ({hours} UTC): ' + (', '.join(names) or '-'))


def stat(site_name: str) -> dict:
    return STATS.setdefault(site_name, {'mode': SITES[site_name]['mode'], 'jobs': 0, 'skipped': 0, 'errors': 0})


def keep(site: dict, title: str) -> bool:
    """Optional title filters, for boards that mix AI-training roles with other jobs."""
    t = title.lower()
    include = [w.lower() for w in site.get('title_include', [])]
    exclude = [w.lower() for w in site.get('title_exclude', [])]
    if include and not any(w in t for w in include):
        return False
    return not any(w in t for w in exclude)


def add_job(site: dict, job: dict) -> None:
    if not job['title'] or not keep(site, job['title']) or job['job_key'] in SEEN_KEYS:
        stat(site['name'])['skipped'] += 1
        return
    SEEN_KEYS.add(job['job_key'])
    template = site.get('referral_template')
    job['referral_url'] = template.format(url=job['url'], source_id=job['source_id']) if template else None
    job['site'] = site['name']
    JOBS.append(job)
    stat(site['name'])['jobs'] += 1


def start_requests(site: dict) -> list[Request]:
    """One request per page when the site sets "pages" (and optionally "page_param"), else one request."""
    pages = int(site.get('pages', 1))
    if pages <= 1:
        return [start_request(site)]
    param = site.get('page_param', 'page')
    joiner = '&' if '?' in site['url'] else '?'
    return [start_request(site, url=f"{site['url']}{joiner}{param}={n}") for n in range(1, pages + 1)]


def start_request(site: dict, label: str | None = None, url: str | None = None) -> Request:
    payload = site.get('payload')
    return Request.from_url(
        url or site['url'],
        method=site.get('method', 'GET'),
        headers=site.get('headers'),
        payload=json.dumps(payload) if isinstance(payload, (dict, list)) else payload,
        label=label,
        user_data={'site': site['name']},
    )


def detail_globs(site: dict) -> list[Glob]:
    return [Glob(pattern) for pattern in site.get('detail_url_globs', [])]


async def count_failures(context, error: Exception) -> None:
    name = context.request.user_data.get('site')
    if name in SITES:
        # A job whose own page failed is left out: a half-empty copy would overwrite the saved one.
        stat(name)['errors'] += 1
    context.log.error(f'[{name}] gave up on {context.request.url}: {error}')


# ---------- mode: json ----------

async def run_json(sites: list[dict]) -> None:
    queue = await RequestQueue.open(alias='json')
    # Documented job-board APIs are meant for programmatic access, so robots.txt
    # on their API hosts is not consulted here.
    crawler = HttpCrawler(request_manager=queue, concurrency_settings=POLITE, max_request_retries=2)
    crawler.failed_request_handler(count_failures)

    @crawler.router.default_handler
    async def handle(context: HttpCrawlingContext) -> None:
        site = SITES[context.request.user_data['site']]
        data = json.loads(await context.http_response.read())
        jobs = JSON_PARSERS[site['parser']](data, site)
        if site.get('detail_url') and site['parser'] in DETAIL_PARSERS:
            # The list lacks description/countries: fetch each job's own record first.
            await context.add_requests([
                Request.from_url(site['detail_url'].format(source_id=job['source_id']), label='JSON_DETAIL',
                                 user_data={'site': site['name'], 'job': job})
                for job in jobs if job['title'] and job['job_key'] not in SEEN_KEYS])
            context.log.info(f"[{site['name']}] {len(jobs)} jobs listed, fetching their details")
            return
        for job in jobs:
            add_job(site, job)
        context.log.info(f"[{site['name']}] {stat(site['name'])['jobs']} jobs kept")

    @crawler.router.handler('JSON_DETAIL')
    async def handle_detail(context: HttpCrawlingContext) -> None:
        site = SITES[context.request.user_data['site']]
        job = dict(context.request.user_data['job'])
        data = json.loads(await context.http_response.read())
        add_job(site, DETAIL_PARSERS[site['parser']](job, data, site))

    await crawler.run([request for s in sites for request in start_requests(s)])


# ---------- mode: sitemap ----------

LOC = re.compile(r'<loc>\s*(.*?)\s*</loc>', re.S | re.I)
# Many small pages from one host: a little faster than POLITE, still gentle.
SITEMAP_PACE = ConcurrencySettings(min_concurrency=1, desired_concurrency=2, max_concurrency=3, max_tasks_per_minute=60)


# A 403 means the site refuses this machine. Retrying from the same machine rarely helps,
# so: 1 session retry instead of Crawlee's 10, and after BLOCKED_STREAK refused pages in a
# row the site is given up for this run (whatever it already returned is kept).
BLOCKED_STREAK = 10


def is_blocked(error: Exception) -> bool:
    text = f'{type(error).__name__} {error}'
    return '403' in text or 'blocked' in text.lower()


async def run_sitemap(sites: list[dict]) -> None:
    """Read sitemap.xml (or a sitemap index), then each job page's schema.org JobPosting.

    sites.json: "url" is the sitemap, "detail_url_contains" picks the job pages
    (e.g. "/post/"), "max_jobs" caps how many pages are fetched per run, and
    "page_parser" names a PAGE_PARSERS reader for pages without a JobPosting.
    Each site gets its own crawl, so a site that refuses us cannot hold up the others.
    """
    for site in sites:
        await run_one_sitemap(site)


async def run_one_sitemap(site: dict) -> None:
    name = site['name']
    queue = await RequestQueue.open(alias=f'sitemap-{name}')
    crawler = HttpCrawler(
        request_manager=queue, concurrency_settings=SITEMAP_PACE, max_request_retries=2, max_session_rotations=1,
        respect_robots_txt_file=True,
    )
    streak = {'refused': 0}

    @crawler.failed_request_handler
    async def failed(context, error: Exception) -> None:
        await count_failures(context, error)
        if not is_blocked(error):
            return
        stat(name)['blocked'] = True
        streak['refused'] += 1
        if streak['refused'] == 1 and context.request.label != 'DETAIL':
            context.log.warning(f'[{name}] refused the sitemap (403): nothing to crawl this run')
        if streak['refused'] >= BLOCKED_STREAK:
            context.log.warning(f'[{name}] {BLOCKED_STREAK} pages in a row refused (403): giving up for this run')
            crawler.stop(f'{name} is refusing requests')

    @crawler.router.default_handler
    async def sitemap(context: HttpCrawlingContext) -> None:
        xml = (await context.http_response.read()).decode('utf-8', 'replace')
        urls = [html.unescape(u) for u in LOC.findall(xml)]
        if '<sitemapindex' in xml:
            await context.add_requests([Request.from_url(u, user_data={'site': name}) for u in urls])
            return
        wanted = site.get('detail_url_contains', '')
        pages = [u for u in urls if wanted in u]
        limit = int(site.get('max_jobs', 1000))
        pages = pages[:max(0, limit - stat(name).setdefault('pages', 0))]
        stat(name)['pages'] += len(pages)
        await context.add_requests([Request.from_url(u, label='DETAIL', user_data={'site': name}) for u in pages])
        context.log.info(f'[{name}] {len(pages)} job pages queued from {context.request.url}')

    @crawler.router.handler('DETAIL')
    async def detail(context: HttpCrawlingContext) -> None:
        streak['refused'] = 0
        page = (await context.http_response.read()).decode('utf-8', 'replace')
        url = context.request.url
        reader = PAGE_PARSERS.get(site.get('page_parser', ''), parse_jobposting_page)
        job = reader(page, url, site)
        if job is None:
            stat(name)['skipped'] += 1
            context.log.warning(f'[{name}] no open JobPosting on {url}')
            return
        add_job(site, job)

    stat(name)
    await crawler.run([start_request(site)])
    await queue.drop()


# ---------- mode: html ----------

async def run_html(sites: list[dict]) -> None:
    queue = await RequestQueue.open(alias='html')
    crawler = BeautifulSoupCrawler(
        request_manager=queue, concurrency_settings=POLITE, max_request_retries=2, respect_robots_txt_file=True,
    )
    crawler.failed_request_handler(count_failures)

    @crawler.router.default_handler
    async def listing(context: BeautifulSoupCrawlingContext) -> None:
        site = SITES[context.request.user_data['site']]
        if site.get('link_pattern'):
            # Job paths read straight from the listing's HTML (for relative links that resolve
            # differently once the server adds a trailing slash), joined to link_base.
            from urllib.parse import urljoin
            skip = set(site.get('link_exclude', []))
            found = []
            for path in re.findall(site['link_pattern'], str(context.soup)):
                if path not in skip and path not in found:
                    found.append(path)
            await context.add_requests([
                Request.from_url(urljoin(site['link_base'], p), label='DETAIL', user_data={'site': site['name']})
                for p in found[:site.get('max_jobs', 200)]])
            context.log.info(f"[{site['name']}] {len(found)} job links on the listing")
            return
        await context.enqueue_links(
            selector=site.get('link_selector', 'a'), include=detail_globs(site), label='DETAIL',
            user_data={'site': site['name']}, limit=site.get('max_jobs', 200),
        )
        if site.get('next_page_selector'):
            await context.enqueue_links(selector=site['next_page_selector'], user_data={'site': site['name']})

    @crawler.router.handler('DETAIL')
    async def detail(context: BeautifulSoupCrawlingContext) -> None:
        site = SITES[context.request.user_data['site']]
        if site.get('page_parser'):  # a PAGE_PARSERS reader instead of CSS selectors
            url = context.request.loaded_url or context.request.url
            job = PAGE_PARSERS[site['page_parser']](str(context.soup), url, site)
            if job:
                add_job(site, job)
            return
        found = {}
        for field, selector in site.get('selectors', {}).items():
            node = context.soup.select_one(selector)
            found[field] = clean_text(str(node)) if node else ''
        url = context.request.loaded_url or context.request.url
        add_job(site, make_job(site['platform'], url.rstrip('/').rsplit('/', 1)[-1], found.get('title', ''), url,
                               location=found.get('location', ''), pay_text=found.get('pay', ''),
                               description=found.get('description', ''), posted_at=found.get('posted_at')))

    await crawler.run([start_request(s) for s in sites])


# ---------- mode: custom ----------
# A site with its own reader module, for sites whose list needs grouping across pages
# before the job pages are read (Alignerr: one role posted once per city).

async def run_custom(sites: list[dict]) -> None:
    from crawler import aligned, alignerr, appen, atlas, begun, braintrust, imerit, mindrift, rise, rustlabs, telus, transperfect

    runners = {'alignerr': alignerr.crawl, 'begun': begun.crawl, 'mindrift': mindrift.crawl, 'telus': telus.crawl, 'imerit': imerit.crawl,
               'rustlabs': rustlabs.crawl, 'appen': appen.crawl, 'braintrust': braintrust.crawl, 'atlas': atlas.crawl,
               'transperfect': transperfect.crawl, 'aligned': aligned.crawl, 'rise': rise.crawl}
    for site in sites:
        st = stat(site['name'])
        try:
            jobs = await runners[site['runner']](site, st)
        except Exception as error:  # one site failing must not stop the others
            st['errors'] += 1
            print(f"[{site['name']}] failed: {error}")
            continue
        for job in jobs:
            add_job(site, job)
        print(f"[{site['name']}] {st.get('listed', 0)} listings or feed calls, {st.get('roles', 0)} roles, {st['jobs']} jobs kept")


# ---------- mode: browser ----------

async def run_browser(sites: list[dict]) -> None:
    from crawlee.crawlers import PlaywrightCrawler, PlaywrightCrawlingContext  # heavy import, only when needed

    queue = await RequestQueue.open(alias='browser')
    launch = {'executable_path': os.environ['BROWSER_EXECUTABLE']} if os.environ.get('BROWSER_EXECUTABLE') else None
    crawler = PlaywrightCrawler(
        request_manager=queue, concurrency_settings=POLITE, max_request_retries=2, respect_robots_txt_file=True,
        headless=True, browser_launch_options=launch,
    )
    crawler.failed_request_handler(count_failures)

    async def text_of(page, selector: str) -> str:
        locator = page.locator(selector).first
        try:
            return clean_text(await locator.inner_text(timeout=5_000)) if await locator.count() else ''
        except Exception:
            return ''

    @crawler.router.default_handler
    async def listing(context: PlaywrightCrawlingContext) -> None:
        site = SITES[context.request.user_data['site']]
        if site.get('wait_for'):
            await context.page.wait_for_selector(site['wait_for'], timeout=20_000)
        await context.enqueue_links(
            selector=site.get('link_selector', 'a'), include=detail_globs(site), label='DETAIL',
            user_data={'site': site['name']}, limit=site.get('max_jobs', 200),
        )

    @crawler.router.handler('DETAIL')
    async def detail(context: PlaywrightCrawlingContext) -> None:
        site = SITES[context.request.user_data['site']]
        if site.get('detail_wait_for'):
            await context.page.wait_for_selector(site['detail_wait_for'], timeout=20_000)
        found = {f: await text_of(context.page, sel) for f, sel in site.get('selectors', {}).items()}
        url = context.page.url
        add_job(site, make_job(site['platform'], url.rstrip('/').rsplit('/', 1)[-1], found.get('title', ''), url,
                               location=found.get('location', ''), pay_text=found.get('pay', ''),
                               description=found.get('description', ''), posted_at=found.get('posted_at')))

    await crawler.run([start_request(s) for s in sites])


# ---------- entry point ----------

def read_upload(upload_id: int) -> bool:
    """Jobs read in Abdul's browser for a site that blocks cloud servers (micro1, AfterQuery).

    n8n keeps the upload; this reads it back through n8n's webhook (same key as the
    intake) and parses it with the site's usual parser, so the jobs are the same as a crawl's."""
    import httpx

    base = os.environ.get('N8N_WEBHOOK_URL', '').strip()
    url = os.environ.get('N8N_UPLOAD_URL', '').strip() or (base.rsplit('/', 1)[0] + '/codavibe-browser-upload' if base else '')
    if not url:
        print('N8N_WEBHOOK_URL is not set: cannot read the upload.')
        return False
    response = httpx.get(url, params={'id': upload_id}, timeout=60,
                         headers={'X-Crawler-Key': os.environ.get('N8N_WEBHOOK_SECRET', '').strip()})
    response.raise_for_status()
    data = response.json()
    if isinstance(data, list):
        data = data[0] if data else {}
    name = data.get('site')
    if name not in SITES or name not in UPLOAD_PARSERS:
        print(f'Upload {upload_id}: site {name!r} is not one this run was started for ({", ".join(SITES)}).')
        return False
    site = SITES[name]
    st = stat(name)
    st['mode'] = 'browser upload'
    items = data.get('items')
    for job in UPLOAD_PARSERS[name](items, site):
        add_job(site, job)
    print(f"[{name}] upload {upload_id}: {len(items) if isinstance(items, list) else 'listing'} items read, {st['jobs']} jobs kept")
    return True


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--config', default=str(ROOT / 'sites.json'))
    parser.add_argument('--site', help='crawl only this site (by name), even if disabled')
    parser.add_argument('--group', type=int, choices=range(1, GROUPS + 1), metavar='1-8',
                        help='crawl only the enabled sites in this group')
    parser.add_argument('--show-groups', action='store_true', help='print the groups and exit')
    parser.add_argument('--count', action='store_true', help='print how many sites would be crawled and exit')
    parser.add_argument('--dry-run', action='store_true', help='save output/jobs.json but do not post to n8n')
    parser.add_argument('--needs-browser', action='store_true', help='print true/false and exit')
    parser.add_argument('--upload', type=int, metavar='ID',
                        help='parse the jobs uploaded from your browser (n8n "browser refresh") instead of crawling')
    args = parser.parse_args()

    load_dotenv(ROOT / '.env')
    if args.show_groups:
        show_groups(Path(args.config))
        return 0
    SITES.update(load_sites(Path(args.config), args.site or None, args.group))
    if args.count:
        print(len(SITES))
        return 0
    if args.needs_browser:
        print('true' if any(s['mode'] == 'browser' for s in SITES.values()) else 'false')
        return 0

    started = datetime.now(timezone.utc)
    if args.upload:
        if not read_upload(args.upload):
            return 1
    else:
        for mode, runner in (('json', run_json), ('sitemap', run_sitemap), ('html', run_html), ('custom', run_custom),
                             ('browser', run_browser)):
            group = [s for s in SITES.values() if s['mode'] == mode]
            for s in group:
                stat(s['name'])
            if group:
                await runner(group)

    run = {
        'group': args.group,
        'source': 'browser upload' if args.upload else 'crawl',
        'run_id': os.environ.get('GITHUB_RUN_ID') or started.strftime('local-%Y%m%d-%H%M%S'),
        'started_at': started.isoformat(),
        'finished_at': datetime.now(timezone.utc).isoformat(),
        'total_jobs': len(JOBS),
        'sites': STATS,
    }
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps({'run': run, 'jobs': JOBS}, indent=2, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(run, indent=2))
    print(f'Saved {len(JOBS)} jobs to {OUTPUT.relative_to(ROOT)}')

    if args.dry_run:
        return 0
    if not send_to_n8n(JOBS, run):
        return 1
    # Fail the GitHub run (so GitHub emails you) when nothing came back and something errored.
    # A group with no sites yet is a normal, empty run, and so is a site that refused us
    # (403, e.g. micro1 blocking cloud servers): that shows in the log, not as a failure.
    broken = [n for n, st in STATS.items() if st['errors'] and not st.get('blocked')]
    return 1 if not JOBS and broken else 0


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
