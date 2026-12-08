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
| `crawler/main.py` | Runs the crawl (modes: `json`, `sitemap`, `html`, `browser`). `sitemap` reads a sitemap.xml and the schema.org JobPosting on each listed page (built for micro1, but its job pages block cloud servers, so micro1 now uses its public JSON API). |
| `crawler/parsers.py` | Greenhouse, Lever, Ashby and generic JSON parsers. |
| `crawler/sender.py` | Posts results to n8n in batches of 100. |
| `.github/workflows/crawl.yml` | Every 6 hours (and on "Run workflow"): crawl and send to n8n. |

## Website

The website now lives in its own repo, [serdadoe/codavibe-jobs](https://github.com/serdadoe/codavibe-jobs),
published at https://serdadoe.github.io/codavibe-jobs/. It reads the open jobs from Supabase
30 minutes after each scheduled crawl, so this repo only crawls and sends to n8n.

The `site/` folder and `crawler/build_site.py` here are the old copy and are no longer published.

## Secrets (GitHub > Settings > Secrets and variables > Actions)

- `N8N_WEBHOOK_URL`: the Production URL of your n8n Webhook node
- `N8N_WEBHOOK_SECRET`: the same value you put in the n8n Header Auth credential

## Useful commands

```bash
python -m crawler.main --site mercor --dry-run                 # test one site
python -m crawler.main                                         # crawl all enabled sites and send to n8n
```
