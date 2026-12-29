"""When a job's own page fails, the job is left out of the run and the failure is counted.

The database then keeps its saved copy (a job closes only after days unseen). Sending a half-empty
job instead would overwrite its description, countries and date.
"""
import asyncio
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import httpx

from crawler import appen, imerit, main, mindrift, rustlabs, telus

SAMPLES = Path(__file__).parent / 'samples'
REAL_CLIENT = httpx.AsyncClient


def sample(name):
    return (SAMPLES / name).read_text(encoding='utf-8')


def run(module, answer):
    """module.crawl() against a pretend web: answer(url) gives the page text or an error status."""
    def reply(request):
        got = answer(str(request.url))
        return httpx.Response(got) if isinstance(got, int) else httpx.Response(200, text=got)

    async def no_wait(*_):
        pass

    stat = {'jobs': 0, 'skipped': 0, 'errors': 0}
    client = lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(reply), **kw)
    with mock.patch.object(httpx, 'AsyncClient', client), mock.patch.object(asyncio, 'sleep', no_wait):
        jobs = asyncio.run(module.crawl({'platform': 'x'}, stat))
    return jobs, stat


class FailedPages(unittest.TestCase):
    def test_mindrift(self):
        card = sample('mindrift.html')
        home = card + card.replace('F2A8515134', 'B0B0B0B0B0')
        jobs, stat = run(mindrift, lambda url: home if 'mindrift.ai' in url else 503 if 'B0B0' in url else sample('mindrift_detail.json'))
        self.assertEqual(([j['source_id'] for j in jobs], stat['errors']), (['F2A8515134'], 1))

    def test_telus(self):
        row = json.loads(sample('telus.json'))['data'][0]
        listing = json.dumps({'data': [row, {**row, 'id': 2}]})
        known = json.dumps({'jobs': [{'id': f'telus:{n}', 'platform': 'telus'} for n in (3, 4)]})

        def answer(url):
            if 'list-job-posts' in url:
                return listing
            if 'jobs.json' in url:
                return known
            return {'2': 503, '3': 503, '4': 404}.get(url.split('/')[-2]) or sample('telus_detail.json')
        jobs, stat = run(telus, answer)
        self.assertEqual(([j['source_id'] for j in jobs], stat['errors'], stat['closed']), (['129584'], 2, 1))

    def test_imerit(self):
        listing = '<a href="/en/jobs/1"></a><a href="/en/jobs/2"></a>'
        jobs, stat = run(imerit, lambda url: listing if '?page=' in url else 503 if url.endswith('/2') else sample('imerit_two.html'))
        self.assertEqual(([j['source_id'] for j in jobs], stat['errors']), (['1'], 1))

    def test_rustlabs(self):
        jobs, stat = run(rustlabs, lambda url: 503 if url.endswith('/ml') else sample('rustlabs_field.html') if '/fields/' in url else sample('rustlabs_home.html'))
        self.assertNotIn('field-ml', [j['source_id'] for j in jobs])
        self.assertEqual((len(jobs), stat['errors']), (6, 1))

    def test_appen(self):
        home = "<script>var EXPERT=['a','b'];</script>"
        listing = json.dumps([{'slug': 'a', 'link': '', 'date_gmt': '2026-12-01T00:00:00', 'title': {'rendered': 'A'},
                               'content': {'rendered': sample('appen.html')}}])
        jobs, stat = run(appen, lambda url: listing if 'wp-json' in url else home)
        self.assertEqual(([j['source_id'] for j in jobs], stat['errors']), (['expert-a'], 1))

    def test_a_failed_record_in_the_main_crawler(self):  # Meridial: list first, then one record per job
        job = {'title': 'A', 'job_key': 'meridial:1', 'source_id': '1', 'url': 'https://x'}
        context = SimpleNamespace(log=mock.Mock(), request=SimpleNamespace(url='https://x', user_data={'site': 'm', 'job': job}))
        with mock.patch.dict(main.SITES, {'m': {'name': 'm', 'mode': 'json'}}), mock.patch.dict(main.STATS, clear=True), mock.patch.object(main, 'JOBS', []):
            asyncio.run(main.count_failures(context, Exception('503')))
            self.assertEqual((main.JOBS, main.STATS['m']['errors']), ([], 1))


if __name__ == '__main__':
    unittest.main()
