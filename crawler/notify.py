"""Tell n8n how this run went, whatever happened (the last step of crawl.yml, always run).

n8n turns it into one Telegram message per run, so every hourly run is visible: what was
crawled, how many jobs each site gave, and whether the run failed. A run with nothing to
crawl (an empty group) and a run that crashed before sending anything still report.

Usage (in GitHub Actions):  python -m crawler.notify --status success|failure|cancelled --args "$ARGS"
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--status', default='unknown')
    parser.add_argument('--args', default='')
    parser.add_argument('--started', default='')
    a = parser.parse_args()

    group = re.search(r'--group (\d+)', a.args)
    site = re.search(r'--site (\S+)', a.args)
    upload = '--upload' in a.args
    sites = json.loads((ROOT / 'sites.json').read_text(encoding='utf-8'))['sites']
    off, daily = [], []
    if group:
        planned = [s['name'] for s in sites if s.get('group') == int(group.group(1)) and s.get('enabled', True)]
        off = [s['name'] for s in sites if s.get('group') == int(group.group(1)) and not s.get('enabled', True)]
        daily = [s['name'] for s in sites if s.get('group') == int(group.group(1)) and s.get('enabled', True) and s.get('daily')]
    elif site:
        planned = [site.group(1)]
    else:
        planned = [s['name'] for s in sites if s.get('enabled', True) and 'example' not in s['name']]

    out = ROOT / 'output' / 'jobs.json'
    summary = json.loads(out.read_text(encoding='utf-8'))['run'] if out.exists() else None
    repo, run_id = os.environ.get('GITHUB_REPOSITORY', ''), os.environ.get('GITHUB_RUN_ID', '')
    payload = {
        'status': a.status,
        'event': os.environ.get('GITHUB_EVENT_NAME', ''),
        'group': int(group.group(1)) if group else None,
        'site': site.group(1) if site else None,
        'source': 'browser upload' if upload else 'crawl',
        'dry_run': '--dry-run' in a.args,
        'planned': planned,
        'off': off,
        'daily': daily,
        'daily_at': {s['name']: f"{s.get('daily_hour', s['group'] - 1):02d}:17"
                     for s in sites if s['name'] in daily} if group else None,
        'summary': summary,
        'started_at': a.started or None,
        'finished_at': datetime.now(timezone.utc).isoformat(),
        'log': f'https://github.com/{repo}/actions/runs/{run_id}' if repo and run_id else '',
    }

    base = os.environ.get('N8N_WEBHOOK_URL', '').strip()
    if not base:
        print('N8N_WEBHOOK_URL is not set: no run update sent.')
        return 0
    url = base.rsplit('/', 1)[0] + '/crawler-run-status'
    request = urllib.request.Request(url, data=json.dumps(payload).encode(), method='POST', headers={
        'Content-Type': 'application/json', 'X-Crawler-Key': os.environ.get('N8N_WEBHOOK_SECRET', '').strip()})
    try:  # standard library only, so it works even when installing the dependencies failed
        with urllib.request.urlopen(request, timeout=30) as response:
            print(f'Run update sent: HTTP {response.status}')
    except (urllib.error.URLError, OSError) as error:
        print(f'Run update not sent: {error}')
    return 0  # never fail the run because of the message


if __name__ == '__main__':
    sys.exit(main())
