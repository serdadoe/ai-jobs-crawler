"""Send crawl results to an n8n Webhook node.

Jobs go in batches (100 per request by default) so no single request gets too
large. Every batch carries the run summary, and a run with zero jobs still sends
one empty batch, so n8n always hears about the run and can alert on failures.
"""

from __future__ import annotations

import os
import time

import httpx


def send_to_n8n(jobs: list[dict], run: dict, batch_size: int = 100) -> bool:
    url = os.environ.get('N8N_WEBHOOK_URL', '').strip()
    secret = os.environ.get('N8N_WEBHOOK_SECRET', '').strip()
    if not url:
        print('N8N_WEBHOOK_URL is not set: results saved to output/jobs.json only.')
        return True

    headers = {'X-Crawler-Key': secret}
    batches = [jobs[i:i + batch_size] for i in range(0, len(jobs), batch_size)] or [[]]

    with httpx.Client(timeout=60) as client:
        for number, batch in enumerate(batches, start=1):
            payload = {'run': {**run, 'batch': number, 'batches': len(batches)}, 'jobs': batch}
            for attempt in range(1, 4):
                try:
                    response = client.post(url, json=payload, headers=headers)
                    response.raise_for_status()
                    print(f'Sent batch {number}/{len(batches)} ({len(batch)} jobs): HTTP {response.status_code}')
                    break
                except httpx.HTTPError as error:
                    print(f'Batch {number} attempt {attempt} failed: {error}')
                    if attempt == 3:
                        return False
                    time.sleep(5 * attempt)
    return True
