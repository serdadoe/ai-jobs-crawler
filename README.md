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
| `.github/workflows/crawl.yml` | Every 6 hours (and on "Run workflow"): crawl, send to n8n, publish the website. |

## Website (GitHub Pages)

The `site/` folder is a static website in English and Bahasa Indonesia (EN/ID switch in the header).
After every full crawl, `crawler/build_site.py` writes `site/data/jobs.json` and the workflow
publishes `site/` to GitHub Pages. Pushing a change to `site/`, `crawler/` or `sites.json` redeploys it.

| File | What it is |
| --- | --- |
| `site/index.html`, `jobs.html`, `job.html` | Home, job list with filters, job detail |
| `site/app.js` | Draws the pages from `data/jobs.json` |
| `site/i18n.js` | Every interface text in EN and ID |
| `site/config.js` | Site name and Telegram bot link (empty = "Coming soon") |
| `crawler/build_site.py` | Adds field, who can apply, excerpt and flags to each job |

Preview locally: `python -m crawler.main --dry-run && python -m crawler.build_site`, then
`python -m http.server -d site 8000` and open http://localhost:8000.

## Secrets (GitHub > Settings > Secrets and variables > Actions)

- `N8N_WEBHOOK_URL`: the Production URL of your n8n Webhook node
- `N8N_WEBHOOK_SECRET`: the same value you put in the n8n Header Auth credential

## Useful commands

```bash
python -m crawler.main --site mercor --dry-run                 # test one site
python -m crawler.main                                         # crawl all enabled sites and send to n8n
```
