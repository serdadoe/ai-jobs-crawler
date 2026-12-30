# AI training jobs crawler

Crawls AI-training job sources with [Crawlee for Python](https://crawlee.dev/python/), runs on GitHub Actions
(started every hour by an n8n scheduler), and posts the results to an n8n Webhook.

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
| `.github/workflows/crawl.yml` | Every hour, one group of sites (and on "Run workflow"): crawl and send to n8n. |


## Schedule and groups

Every site in `sites.json` has a `"group"` from 1 to 8. The n8n workflow "Codavibe Jobs:
crawler scheduler" starts `crawl.yml` every hour at minute 17 (UTC) with the group that
is due (`UTC hour % 8 + 1`), so each site is crawled 3 times a day. GitHub's own schedule
is not used because it started runs hours late or skipped them. If a start fails, n8n
sends a Telegram message.

| Group | Crawled at (UTC) |
|---|---|
| 1 | 00:17, 08:17, 16:17 |
| 2 | 01:17, 09:17, 17:17 |
| 3 | 02:17, 10:17, 18:17 |
| 4 | 03:17, 11:17, 19:17 |
| 5 | 04:17, 12:17, 20:17 |
| 6 | 05:17, 13:17, 21:17 |
| 7 | 06:17, 14:17, 22:17 |
| 8 | 07:17, 15:17, 23:17 |

A new site without `"group"` goes to the group with the fewest sites: empty groups
fill first (lowest number on a tie), then the groups fill up evenly. A switched-off
site keeps its group (afterquery holds group 5).

Meridial has two sources, both in group 2: its marketplace (the jobs that take the
referral link; each job's own public record adds the description, pay and eligible
countries) and its Greenhouse board. The site build drops a Greenhouse posting whose
title matches a marketplace job, so the referral version is shown.

iMerit (group 2, `crawler/imerit.py`) and Innodata (group 7) have no referral link. iMerit: the
Scholars job board (scholars.net/en/jobs), list pages then each role page for dates, every eligible
country and the description; pay is rarely stated. Innodata: its Greenhouse board, with the same
role posted per US state merged into one, and staff roles (research, product, sales, office jobs,
yearly salaries) left out. Pila8 was checked and skipped: its projects are written into the app
code, with no job pages.

Remo Experts (group 1), TELUS Digital AI (group 3) and Mindrift (group 4) have no referral
link. Remo: one public request to rex.zone/get-open-opportunities (pay is free text; hourly
figures are read, anything else stays as text). TELUS: the public list behind
telusinternational.ai/opportunities, then each role's public record for the description.
That list changes with the visitor's location, so `crawler/telus.py` also rechecks every TELUS
role already on the site and keeps it while its record says "active".
Mindrift (`crawler/mindrift.py`): the open project cards on mindrift.ai/apply, each read from
Toloka's Workable board for description and location; the Workable board itself repeats the
same projects hundreds of times, so the cards are the list.

Group 5 holds Babel Audio, Outlier and RWS TrainAI (AfterQuery there is off and refreshed
from the browser). Each is one public JSON request with full descriptions and no referral
link: Babel's tRPC list behind babel.audio/jobs (pay per hour of recorded audio), Outlier's
job-board list behind app.outlier.ai/opportunities (POST `{}`; pay is a maximum), and RWS's
Lever board `rws` (all TrainAI roles; the rate is read from the text, "Rate: 7 USD/hour").

micro1 is on in group 4 on trial: it usually answers 403 to data-centre networks
(GitHub Actions and PikaPods, tested 9 Dec 2026), but some GitHub runs get through. In
sitemap mode a refused site gets 1 retry per page and is given up after 10 refused pages
in a row; such a run is not marked as failed. It always works from a home connection:
`python -m crawler.main --site micro1` (needs N8N_WEBHOOK_URL and N8N_WEBHOOK_SECRET
in `.env`). To pin
a site, set its `"group"` yourself. `python -m crawler.main --show-groups` prints the
current plan. Hours with no sites end the run in a few seconds.

Run workflow (Actions tab) takes a site name, a group number, or neither (every
enabled site). n8n summarises new jobs every hour at :32, and the website repo
publishes every 3 hours at :47. Jobs not seen for 2 days are closed (3 days for DataAnnotation, which is crawled once a
day, and 7 days for micro1 and AfterQuery, which are refreshed from a home computer
rather than GitHub).

A site with `"daily": true` (DataAnnotation) is crawled only in its group's first slot
of the day; manual runs always include it.

## Website

The website now lives in its own repo, [serdadoe/codavibe-jobs](https://github.com/serdadoe/codavibe-jobs),
published at https://serdadoe.github.io/codavibe-jobs/. It reads the open jobs from Supabase
every 3 hours, so this repo only crawls and sends to n8n.

The `site/` folder and `crawler/build_site.py` here are the old copy and are no longer published.

## Secrets (GitHub > Settings > Secrets and variables > Actions)

- `N8N_WEBHOOK_URL`: the Production URL of your n8n Webhook node
- `N8N_WEBHOOK_SECRET`: the same value you put in the n8n Header Auth credential

## Useful commands

```bash
python -m crawler.main --site mercor --dry-run                 # test one site
python -m crawler.main                                         # crawl all enabled sites and send to n8n
python -m unittest discover tests                              # check the parsers against saved sample pages
node --test tests/browser-refresh.test.js                      # check the bookmark
```

## Browser refresh (micro1, AfterQuery, Turing links)

micro1 and AfterQuery refuse cloud servers (403 and a bot challenge), so they are also
refreshed from Abdul's own browser. The "Codavibe refresh" bookmark, clicked on a
jobs.micro1.ai job page or on experts.afterquery.com/apply, reads the jobs there (micro1:
every /post/ page in the sitemap; AfterQuery: /api/jobs/listings) and uploads them to the
n8n workflow "Codavibe Jobs: browser refresh". n8n keeps the upload in Supabase
(`browser_drops`, 14 days) and starts this workflow with `site` and `upload`; the crawler
reads the upload back (`--upload ID`, same key as the intake) and parses it with the usual
parsers, so the jobs, intake, closing and alerts are the same as for a crawl. The bookmark's source is `tools/browser-refresh.js` (webhook and key left out).

micro1's member area (talent.micro1.ai) opens jobs in an overlay, so they have no address
there. The public pages at jobs.micro1.ai/post/ still work, and the crawler and our links
use those. On micro1's other pages the bookmark shows a link to one: open it, then click
the bookmark again.

Turing's jobs are crawled on schedule (group 3, `work.turing.com/api/jobs/all`), but its
referral links are made per job and only for a logged-in user. Clicked on
work.turing.com/jobs, the same bookmark asks n8n which jobs already have a link, requests
links for the rest from Turing (`/api/referrals/link`, with the page's own login token,
which never leaves Turing) and saves them in Supabase (`referral_links`). The website build
(serdadoe/codavibe-jobs, `scripts/fetch_jobs.py`) joins them in, so scheduled crawls never
overwrite them.

Handshake AI (group 7) is read from joinhandshake.com/ai/opportunities and each role page
(`parse_handshake_page`); every job uses the same referral link.

## Run updates on Telegram

The last step of `crawl.yml` always runs (`crawler/notify.py`): it posts how the run went
(jobs per site, blocked sites, failures, or nothing to crawl) to the n8n webhook
`crawler-run-status` (same key as the intake), and the n8n workflow "Codavibe Jobs: crawler
run updates" sends one Telegram message per run. The problem alerts (blocked, big drop,
platform gone quiet) still come from "Codavibe Jobs: crawler alerts".

Alignerr (group 8, `crawler/alignerr.py`): www.alignerr.com/api/jobs is the public list. The
crawler groups it by role, reads each role's master job page, and lists every master role once,
linked to alignerr.com/jobs/<master id>. No referral link yet. Until 23 Dec 2026 the list repeated
each role once per city (about 5,600 rows, about 390 roles). Around 24 Dec Alignerr cut it to one
row per role: 44 on 28 Dec. Some removed roles still have an active page, but only listed roles
are crawled.

Begun (group 6, once a day at 13:17 UTC via "daily_hour": 13, `crawler/begun.py`): the only public list is the "Featured opportunities"
feed (pollen.begun.com/agent/opportunities/featured, at most 5 per call: one fixed, four
random). The crawler calls it at a polite pace until 60 calls in a row bring nothing new
(about 300 calls, 2-3 minutes, about 200 opportunities). It runs once a day, in group 5's first slot (04:17 UTC), since its opportunities carry no posting date. Because the list comes from random
draws, Begun jobs close after 3 days unseen instead of 2. One referral link for every job.
By 17 Dec 2026 the feed moved the pay bracket from `public_name` to `public_subtitle` and its
descriptions gained `<br>` breaks and Markdown (`**bold**`, `###` headings); the parser reads both
formats. The same day the pool fell to about 158 because Begun closed opportunities (their pages say Closed).


Added 19 Dec 2026, no referral links yet:

- Terac (group 8): the list on terac.com/opportunities, then each opportunity page's schema.org
  JobPosting (html mode, `page_parser: jobposting`). Many pages keep a `validThrough` in the past
  while the list still shows them, so `keep_expired` trusts the list; a pay figure without a unit
  is a one-time payment (`default_pay_unit`). The list mixes AI-training tasks with paid
  interviews and surveys; Terac's own staff roles ("@ Terac") are left out.
- rustLabs (group 1, `crawler/rustlabs.py`): no job board. The "Open Roles" cards on
  experts.rustlabs.ai plus its six always-open field pages (/fields/<field>), the fields with the
  site-wide pay of $20-100+ an hour.
- Welo Data (group 2): Welo Global's Lever board `weloglobal` (`parse_welo`). Only the remote AI
  teams (AI Trainers Network, data validation, annotation and collection, SMEs) are kept; the
  translation, on-site lab and full-time office jobs on the same board are left out.
- SME Careers by SuperAnnotate (group 3): the public list behind sme.careers/jobs, 100 a page
  (`pages: 6`). No job pages or posted dates; each job links to its apply page.
- Appen (group 4, `crawler/appen.py`): Appen's own task list needs a login (experts.appen.com) and its
  Greenhouse board holds only staff roles. One call to the public WordPress API of appenexperts.com
  returns its public pages: the always-open expert pages (9 on 29 Dec 2026: accounting, legal, medical,
  software and so on, each with a top hourly rate) and the paid project pages (19), each for one language
  and country. They are told apart by layout, so new ones of both kinds are picked up by themselves.
  Refer-a-friend pages and pages still showing "[PAY RATE]" are left out. The countries that cannot join
  as an expert (Kenya, Venezuela, Myanmar, Tanzania, Nigeria) are read from the home page's script.
- OneForma (group 6): the public WordPress list behind oneforma.com/projects
  (`wp-json/wp/v2/job`, one call, about 30 projects) with countries and languages (`parse_oneforma`).
  Pay is read from the "Compensation" or "Pay:" line when it has a figure; otherwise its sentence
  ("Paid per hour, in USD") is kept as pay text.
- Sovrano AI (group 7): the public tRPC list behind app.sovrano.ai/opportunities
  (`job.publicListPlatform`, `parse_sovrano`). It also returns closed listings; only "published"
  ones are kept, and the Campus Ambassador listing is left out. Pay is USD or EUR per hour. Links
  open app.sovrano.ai/opportunities?jobId=<id> (there are no job pages).

Added 28 Dec 2026, no referral links:

- Aurora Studio (group 8): Lionbridge's platform for AI data work. The projects on
  ai-opportunities.lionbridge.com come from its public Lever board on Lever's EU host
  (`api.eu.lever.co/v0/postings/lionbridge`, `parse_aurora`, 38 projects: audio recording and paid
  surveys). "OPEN TO ALL LOCATIONS" among a posting's places means anyone can apply.
- Braintrust (group 1, `crawler/braintrust.py`): a freelance marketplace (161 jobs, 102 of them
  AI-training work). Kept: postings by the AI labs and data companies in `AI_CLIENTS`, and any other
  posting whose title says AI training, evaluation, annotation or data collection. robots.txt closes
  its `/api`, so the list and job pages are read. Posted dates are approximate ("2 months ago").
- Atlas Capture (group 2, `crawler/atlas.py`): no job board. Its one standing offer is listed: film
  chores at home with the iPhone app, paid per approved hour (no figure is published).

Added 29 Dec 2026, no referral links:

- TransPerfect / DataForce (group 4, `crawler/transperfect.py`): two public places. DataForce's community
  site (dataforcecommunity.transperfect.com/projects) lists paid projects and studies, 8 remote and 19 on
  site; 4 of them have an empty page and are left out. TransPerfect's Recruitee board has 743 jobs, and
  only freelance or contract ones about training or evaluating AI are kept (6 medical experts, US). The
  old DataForce board on Recruitee is closed.
- Workada (group 6): the sitemap has the same 6 openings as workada.com/opportunities, all US
  (`parse_workada_page`). Openings that share a title get their field added, and pay per accepted task is
  read from the page text.
- Abaka AI (group 3): its Ashby board has 24 jobs, all full-time office jobs. `skip_staff` leaves those
  (and internships) out, so 0 jobs is normal until Abaka posts freelance, contract or project work there.

Added 30 Dec 2026, no referral links:

- Aligned (group 6, `crawler/aligned.py`): alignedhq.ai/opportunities carries all 15 roles in full, remote
  and worldwide. app.alignedhq.ai is only the sign-up and work app.
- Rise Data Labs (group 7, `crawler/rise.py`): experts.risedatalabs.com/jobs carries all 125 jobs in full,
  so one request is enough. The 2 full-time jobs are left out. 90 of the jobs were posted in Sep 2025 and
  30 state no rate. Its United Nations area names ("Western Asia") are turned into countries.
- Vetto AI (group 8, `parse_vetto`): the public list behind work.vetto.ai/opportunities (14 jobs, 7 of them
  talent pools) plus one public record per job. vetto.ai's own `/api` is closed by robots.txt and not used.
