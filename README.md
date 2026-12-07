# AI training jobs crawler

Crawls AI-training job sources with [Crawlee for Python](https://crawlee.dev/python/), runs on a
GitHub Actions schedule, and posts the results to an n8n Webhook.

## Quick start (local)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium        # only needed for browser-mode sites
python -m crawler.main --dry-run             # writes output/jobs.json, sends nothing
```

## Files

| File | What it is |
| --- | --- |
| `sites.json` | One entry per source. Set `enabled` to `true` to crawl it. |
| `crawler/main.py` | Runs the crawl (modes: `json`, `html`, `browser`). |
| `crawler/parsers.py` | Greenhouse, Lever, Ashby and generic JSON parsers. |
| `crawler/sender.py` | Posts results to n8n in batches of 100. |
| `.github/workflows/crawl.yml` | Schedule: every 6 hours, plus a manual "Run workflow" button. |

## Secrets (GitHub > Settings > Secrets and variables > Actions)

- `N8N_WEBHOOK_URL`: the Production URL of your n8n Webhook node
- `N8N_WEBHOOK_SECRET`: the same value you put in the n8n Header Auth credential

## Useful commands

```bash
python -m crawler.main --site mercor --dry-run                 # test one site
python -m crawler.main                                         # crawl all enabled sites and send to n8n
```
