"""Turn raw API responses into one common job shape.

Every parser returns a list of dicts built with make_job(), so the rest of the
pipeline (and n8n) only ever sees one schema, whatever the source.
"""

from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timezone
from typing import Any, Callable

from bs4 import BeautifulSoup

MAX_DESCRIPTION_CHARS = 20_000
BLOCK_TAGS = ['p', 'div', 'li', 'ul', 'ol', 'tr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'section', 'article']


def clean_text(value: Any) -> str:
    """HTML (escaped or not) -> plain text with tidy whitespace."""
    if value is None:
        return ''
    text = html.unescape(str(value))
    if '<' in text and '>' in text:
        soup = BeautifulSoup(text, 'html.parser')
        for br in soup.find_all('br'):
            br.replace_with('\n')
        for block in soup.find_all(BLOCK_TAGS):
            block.append('\n')
        text = soup.get_text()
    text = re.sub(r'[ \t\r\f\v]+', ' ', text)
    text = '\n'.join(line.strip() for line in text.split('\n'))
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()[:MAX_DESCRIPTION_CHARS]


def to_iso(value: Any) -> str | None:
    """Accept ISO strings or epoch milliseconds; return an ISO-8601 UTC string."""
    if value in (None, ''):
        return None
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
    return str(value)


def make_job(
    platform: str,
    source_id: Any,
    title: str,
    url: str,
    *,
    location: str = '',
    employment_type: str = '',
    pay_text: str = '',
    pay_min: float | None = None,
    pay_max: float | None = None,
    pay_currency: str = '',
    pay_unit: str = '',
    description: str = '',
    posted_at: Any = None,
) -> dict:
    sid = str(source_id) if source_id not in (None, '') else hashlib.sha1(url.encode()).hexdigest()[:16]
    desc = clean_text(description)
    return {
        'job_key': f'{platform}:{sid}',
        'platform': platform,
        'source_id': sid,
        'title': clean_text(title),
        'url': url,
        'location': clean_text(location),
        'employment_type': clean_text(employment_type),
        'pay_text': clean_text(pay_text),
        'pay_min': pay_min,
        'pay_max': pay_max,
        'pay_currency': pay_currency or '',
        'pay_unit': pay_unit or '',
        'description': desc,
        'content_hash': hashlib.sha1(desc.encode()).hexdigest(),
        'posted_at': to_iso(posted_at),
        'scraped_at': datetime.now(timezone.utc).isoformat(),
    }


def dig(data: Any, path: str | None) -> Any:
    """Read a dotted path such as 'data.listings' or 'rate.min'. '' returns data itself."""
    if not path:
        return data
    for part in path.split('.'):
        if isinstance(data, list) and part.isdigit():
            data = data[int(part)] if int(part) < len(data) else None
        elif isinstance(data, dict):
            data = data.get(part)
        else:
            return None
    return data


# ---------- ATS parsers (public job-board APIs) ----------

def parse_greenhouse(data: dict, site: dict) -> list[dict]:
    jobs = []
    for j in data.get('jobs', []):
        ranges = j.get('pay_input_ranges') or []
        pay_min = pay_max = None
        currency = ''
        if ranges:
            r = ranges[0]
            pay_min = (r.get('min_cents') or 0) / 100 or None
            pay_max = (r.get('max_cents') or 0) / 100 or None
            currency = r.get('currency_type') or ''
        jobs.append(make_job(
            site['platform'], j.get('id'), j.get('title', ''), j.get('absolute_url', ''),
            location=(j.get('location') or {}).get('name', ''),
            pay_min=pay_min, pay_max=pay_max, pay_currency=currency,
            description=j.get('content', ''),
            posted_at=j.get('first_published') or j.get('updated_at'),
        ))
    return jobs


def parse_lever(data: list, site: dict) -> list[dict]:
    jobs = []
    for j in data if isinstance(data, list) else []:
        cats = j.get('categories') or {}
        salary = j.get('salaryRange') or {}
        jobs.append(make_job(
            site['platform'], j.get('id'), j.get('text', ''), j.get('hostedUrl', ''),
            location=cats.get('location', ''),
            employment_type=cats.get('commitment', ''),
            pay_min=salary.get('min'), pay_max=salary.get('max'),
            pay_currency=salary.get('currency', ''), pay_unit=salary.get('interval', ''),
            description=j.get('descriptionPlain') or j.get('description', ''),
            posted_at=j.get('createdAt'),
        ))
    return jobs


def parse_ashby(data: dict, site: dict) -> list[dict]:
    jobs = []
    for j in data.get('jobs', []):
        if j.get('isListed') is False or (site.get('skip_staff') and j.get('employmentType') in ('FullTime', 'Intern')):
            continue
        comp = j.get('compensation') or {}
        location = j.get('location', '')
        if j.get('workplaceType') == 'Remote':
            country = ((j.get('address') or {}).get('postalAddress') or {}).get('addressCountry')
            location = f'Remote (eligible: {country})' if country else 'Remote'
        jobs.append(make_job(
            site['platform'], j.get('id'), j.get('title', ''), j.get('jobUrl', ''),
            location=location,
            employment_type=j.get('employmentType', ''),
            pay_text=comp.get('compensationTierSummary') or comp.get('scrapeableCompensationSalarySummary') or '',
            description=j.get('descriptionPlain') or j.get('descriptionHtml', ''),
            posted_at=j.get('publishedAt'),
        ))
    return jobs


# ---------- platform parsers (a platform's own public JSON) ----------

# Pay is never converted: a yearly figure is sent as a yearly figure.
PAY_PERIODS = {'hourly': 'hour', 'daily': 'day', 'weekly': 'week', 'monthly': 'month', 'yearly': 'year'}
MERCOR_PAY_UNITS = {**PAY_PERIODS, 'per-task': 'task', 'one-time': 'one-time'}


def parse_mercor(data: dict, site: dict) -> list[dict]:
    """aws.api.mercor.com/work/listings-explore-page: every active public listing in one response."""
    jobs = []
    for j in data.get('listings', []):
        if j.get('status', 'active') != 'active' or j.get('isPrivate') or j.get('disableApplications'):
            continue
        listing_id = j.get('listingId')
        location = j.get('location') or ''
        eligible = j.get('eligibleLocation') or []
        if eligible:
            location = f"{location} (eligible: {', '.join(eligible)})" if location else ', '.join(eligible)
        frequency = j.get('payRateFrequency') or ''
        jobs.append(make_job(
            site['platform'], listing_id, j.get('title', ''), f'https://work.mercor.com/jobs/{listing_id}',
            location=location,
            employment_type=j.get('commitment') or '',
            pay_min=j.get('rateMin'), pay_max=j.get('rateMax'), pay_currency='USD',
            pay_unit=MERCOR_PAY_UNITS.get(frequency, frequency),
            description=j.get('description', ''),
            posted_at=j.get('postedAt') or j.get('createdAt'),
        ))
    return jobs


MERIDIAL_PAY_UNITS = {**PAY_PERIODS, 'per_task': 'task', 'per-task': 'task', 'unit': 'unit'}
# The marketplace's default country list (146 countries in Dec 2026) is on most jobs, like
# micro1's; only a shorter list is a real limit.
MERIDIAL_OPEN_LIST = 100

# ISO 3166 code -> English name the site recognises.
COUNTRY_NAMES = {
    'AD': "Andorra", 'AE': "United Arab Emirates", 'AF': "Afghanistan", 'AG': "Antigua and Barbuda",
    'AI': "Anguilla", 'AL': "Albania", 'AM': "Armenia", 'AO': "Angola", 'AQ': "Antarctica", 'AR': "Argentina",
    'AS': "American Samoa", 'AT': "Austria", 'AU': "Australia", 'AW': "Aruba", 'AX': "Åland Islands",
    'AZ': "Azerbaijan", 'BA': "Bosnia and Herzegovina", 'BB': "Barbados", 'BD': "Bangladesh", 'BE': "Belgium",
    'BF': "Burkina Faso", 'BG': "Bulgaria", 'BH': "Bahrain", 'BI': "Burundi", 'BJ': "Benin",
    'BL': "Saint Barthélemy", 'BM': "Bermuda", 'BN': "Brunei", 'BO': "Bolivia", 'BQ': "Bonaire", 'BR': "Brazil",
    'BS': "Bahamas", 'BT': "Bhutan", 'BV': "Bouvet Island", 'BW': "Botswana", 'BY': "Belarus", 'BZ': "Belize",
    'CA': "Canada", 'CC': "Cocos Islands", 'CD': "DR Congo", 'CF': "Central African Republic",
    'CG': "Republic of the Congo", 'CH': "Switzerland", 'CI': "Ivory Coast", 'CK': "Cook Islands", 'CL': "Chile",
    'CM': "Cameroon", 'CN': "China", 'CO': "Colombia", 'CR': "Costa Rica", 'CU': "Cuba", 'CV': "Cape Verde",
    'CW': "Curaçao", 'CX': "Christmas Island", 'CY': "Cyprus", 'CZ': "Czech Republic", 'DE': "Germany",
    'DJ': "Djibouti", 'DK': "Denmark", 'DM': "Dominica", 'DO': "Dominican Republic", 'DZ': "Algeria",
    'EC': "Ecuador", 'EE': "Estonia", 'EG': "Egypt", 'EH': "Western Sahara", 'ER': "Eritrea", 'ES': "Spain",
    'ET': "Ethiopia", 'FI': "Finland", 'FJ': "Fiji", 'FK': "Falkland Islands", 'FM': "Micronesia",
    'FO': "Faroe Islands", 'FR': "France", 'GA': "Gabon", 'GB': "United Kingdom", 'GD': "Grenada",
    'GE': "Georgia", 'GF': "French Guiana", 'GG': "Guernsey", 'GH': "Ghana", 'GI': "Gibraltar",
    'GL': "Greenland", 'GM': "Gambia", 'GN': "Guinea", 'GP': "Guadeloupe", 'GQ': "Equatorial Guinea",
    'GR': "Greece", 'GS': "South Georgia and the South Sandwich Islands", 'GT': "Guatemala", 'GU': "Guam",
    'GW': "Guinea-Bissau", 'GY': "Guyana", 'HK': "Hong Kong", 'HM': "Heard Island and McDonald Islands",
    'HN': "Honduras", 'HR': "Croatia", 'HT': "Haiti", 'HU': "Hungary", 'ID': "Indonesia", 'IE': "Ireland",
    'IL': "Israel", 'IM': "Isle of Man", 'IN': "India", 'IO': "British Indian Ocean Territory", 'IQ': "Iraq",
    'IR': "Iran", 'IS': "Iceland", 'IT': "Italy", 'JE': "Jersey", 'JM': "Jamaica", 'JO': "Jordan", 'JP': "Japan",
    'KE': "Kenya", 'KG': "Kyrgyzstan", 'KH': "Cambodia", 'KI': "Kiribati", 'KM': "Comoros",
    'KN': "Saint Kitts and Nevis", 'KP': "North Korea", 'KR': "South Korea", 'KW': "Kuwait",
    'KY': "Cayman Islands", 'KZ': "Kazakhstan", 'LA': "Laos", 'LB': "Lebanon", 'LC': "Saint Lucia",
    'LI': "Liechtenstein", 'LK': "Sri Lanka", 'LR': "Liberia", 'LS': "Lesotho", 'LT': "Lithuania",
    'LU': "Luxembourg", 'LV': "Latvia", 'LY': "Libya", 'MA': "Morocco", 'MC': "Monaco", 'MD': "Moldova",
    'ME': "Montenegro", 'MF': "Saint Martin", 'MG': "Madagascar", 'MH': "Marshall Islands",
    'MK': "North Macedonia", 'ML': "Mali", 'MM': "Myanmar", 'MN': "Mongolia", 'MO': "Macau",
    'MP': "Northern Mariana Islands", 'MQ': "Martinique", 'MR': "Mauritania", 'MS': "Montserrat", 'MT': "Malta",
    'MU': "Mauritius", 'MV': "Maldives", 'MW': "Malawi", 'MX': "Mexico", 'MY': "Malaysia", 'MZ': "Mozambique",
    'NA': "Namibia", 'NC': "New Caledonia", 'NE': "Niger", 'NF': "Norfolk Island", 'NG': "Nigeria",
    'NI': "Nicaragua", 'NL': "Netherlands", 'NO': "Norway", 'NP': "Nepal", 'NR': "Nauru", 'NU': "Niue",
    'NZ': "New Zealand", 'OM': "Oman", 'PA': "Panama", 'PE': "Peru", 'PF': "French Polynesia",
    'PG': "Papua New Guinea", 'PH': "Philippines", 'PK': "Pakistan", 'PL': "Poland",
    'PM': "Saint Pierre and Miquelon", 'PN': "Pitcairn", 'PR': "Puerto Rico", 'PS': "Palestine",
    'PT': "Portugal", 'PW': "Palau", 'PY': "Paraguay", 'QA': "Qatar", 'RE': "Réunion", 'RO': "Romania",
    'RS': "Serbia", 'RU': "Russia", 'RW': "Rwanda", 'SA': "Saudi Arabia", 'SB': "Solomon Islands",
    'SC': "Seychelles", 'SD': "Sudan", 'SE': "Sweden", 'SG': "Singapore", 'SH': "Saint Helena", 'SI': "Slovenia",
    'SJ': "Svalbard and Jan Mayen", 'SK': "Slovakia", 'SL': "Sierra Leone", 'SM': "San Marino", 'SN': "Senegal",
    'SO': "Somalia", 'SR': "Suriname", 'SS': "South Sudan", 'ST': "Sao Tome and Principe", 'SV': "El Salvador",
    'SX': "Sint Maarten", 'SY': "Syria", 'SZ': "Eswatini", 'TC': "Turks and Caicos Islands", 'TD': "Chad",
    'TF': "French Southern Territories", 'TG': "Togo", 'TH': "Thailand", 'TJ': "Tajikistan", 'TK': "Tokelau",
    'TL': "Timor-Leste", 'TM': "Turkmenistan", 'TN': "Tunisia", 'TO': "Tonga", 'TR': "Turkey",
    'TT': "Trinidad and Tobago", 'TV': "Tuvalu", 'TW': "Taiwan", 'TZ': "Tanzania", 'UA': "Ukraine",
    'UG': "Uganda", 'UM': "United States Minor Outlying Islands", 'US': "United States", 'UY': "Uruguay",
    'UZ': "Uzbekistan", 'VA': "Vatican City", 'VC': "Saint Vincent and the Grenadines", 'VE': "Venezuela",
    'VG': "Virgin Islands", 'VI': "Virgin Islands", 'VN': "Vietnam", 'VU': "Vanuatu", 'WF': "Wallis and Futuna",
    'WS': "Samoa", 'YE': "Yemen", 'YT': "Mayotte", 'ZA': "South Africa", 'ZM': "Zambia", 'ZW': "Zimbabwe",
}



def parse_meridial_marketplace(data: dict, site: dict) -> list[dict]:
    """api.marketplace.inv.tech/marketplace/opportunities/public: the list (title, pay, date).

    Description and countries come from each opportunity's own public endpoint, see
    meridial_marketplace_detail (sites.json "detail_url")."""
    jobs = []
    for o in data.get('opportunities', []):
        opp_id = o.get('id')
        unit = o.get('rateUnit') or ''
        jobs.append(make_job(
            site['platform'], opp_id, o.get('name', ''), f'https://marketplace.inv.tech/invi/opportunity/{opp_id}',
            location='Remote',
            pay_min=_number(o.get('payRateMin')), pay_max=_number(o.get('payRateMax')),
            pay_currency='USD' if o.get('payRateMin') or o.get('payRateMax') else '',
            pay_unit=MERIDIAL_PAY_UNITS.get(unit, unit),
            posted_at=o.get('postedAt'),
        ))
    return jobs


def meridial_marketplace_detail(job: dict, data: dict, site: dict) -> dict:
    """marketplace/opportunities/{id}/public: description, pay and the countries that can apply."""
    codes = [c for c in data.get('supportedCountryCodes') or [] if c]
    if codes and len(codes) < MERIDIAL_OPEN_LIST:
        location = 'Remote (eligible: ' + ', '.join(COUNTRY_NAMES.get(c, c) for c in codes) + ')'
    else:
        location = 'Remote'
    tests = []
    for req in data.get('requirementSets') or []:
        for v in req.get('requiredVerifications') or []:
            name = v.get('assessmentName')
            if name and name not in [t[0] for t in tests]:
                tests.append((name, v.get('durationMinutes')))
    description = data.get('description') or ''
    if tests:
        description += '<p>Assessments: ' + '; '.join(
            n + (f' ({m} min)' if m else '') for n, m in tests[:6]) + '.</p>'
    rate = (data.get('payRates') or [{}])[0] or {}
    unit = rate.get('rateUnit') or ''
    pay_min = _number(data.get('payRateMin')) or job['pay_min']
    pay_max = _number(data.get('payRateMax')) or job['pay_max']
    return make_job(
        site['platform'], data.get('id') or job['source_id'], data.get('name') or job['title'], job['url'],
        location=location,
        pay_min=pay_min, pay_max=pay_max or pay_min, pay_currency='USD' if pay_min or pay_max else '',
        pay_unit=MERIDIAL_PAY_UNITS.get(unit, unit) or job['pay_unit'],
        description=description,
        posted_at=data.get('postedAt') or job['posted_at'],
    )


def micro1_pay(record: dict) -> tuple[float | None, float | None, str]:
    """The pay micro1's own page shows: the yearly range when there is one, else hourly, else monthly.

    A job with a yearly range often carries an hourly one too ($7-8 beside $220K-350K a year);
    the page never shows that figure (checked on 25 Dec 2026)."""
    def span(value: Any) -> tuple[float | None, float | None]:
        if isinstance(value, dict):
            return _number(value.get('min')), _number(value.get('max'))
        return _number(value), None

    monthly = {'min': record.get('ideal_monthly_salary_min'), 'max': record.get('ideal_monthly_salary_max')}
    for value, unit in ((record.get('ideal_yearly_compensation'), 'year'), (record.get('ideal_hourly_rate'), 'hour'), (monthly, 'month')):
        low, high = span(value)
        if low or high:
            return low, high or low, unit
    return None, None, ''


def parse_micro1(data: dict, site: dict) -> list[dict]:
    """prod-api.micro1.ai/api/v1/job/portal (POST, action get_all_jobs): what www.micro1.ai/experts/opportunities shows.

    No description or eligible countries here (those sit on the job pages, which block cloud servers),
    so the required skills stand in for the description.
    """
    jobs = []
    for j in data.get('data') or []:
        job_id = j.get('job_id')
        if not job_id:
            continue
        pay_min, pay_max, unit = micro1_pay(j)
        skills = j.get('skills') or []
        if isinstance(skills, str):
            skills = [skills]
        jobs.append(make_job(
            site['platform'], job_id, j.get('job_name', ''), f'https://jobs.micro1.ai/post/{job_id}',
            location='Remote',
            employment_type=str(j.get('engagement_type') or 'Contract').replace('-', ' ').title(),
            pay_min=pay_min, pay_max=pay_max, pay_currency='USD' if unit else '', pay_unit=unit,
            description=('Required skills: ' + ', '.join(str(x) for x in skills)) if skills else '',
            posted_at=(j.get('date_posted') or '').replace(' ', 'T') + ('Z' if j.get('date_posted') else '') or None,
        ))
    return jobs


def parse_afterquery(data: dict, site: dict) -> list[dict]:
    """experts.afterquery.com/api/jobs/listings: public JSON behind experts.afterquery.com/apply.

    "jobs" are the open roles and "pools" the standing expert pools; both are listed.
    Each has the pay as "$N/hr", a short description and a "detailPage" with
    responsibilities and required/preferred qualifications, which are added to the
    description. The job page is /apply/<link>. AfterQuery has one invite link per
    expert (not per job), set as referral_template in sites.json.
    """
    jobs = []
    for j in (data.get('jobs') or []) + (data.get('pools') or []):
        if not isinstance(j, dict) or j.get('archived') or not j.get('link'):
            continue
        salary = str(j.get('salary') or '')
        amounts = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', salary.replace(',', ''))]
        hourly = '/hr' in salary or 'hour' in salary.lower()
        detail = j.get('detailPage') or {}
        parts = [str(j.get('description') or '').strip()]
        for key, heading in (('responsibilities', 'Responsibilities'),
                             ('required_qualifications', 'Required qualifications'),
                             ('preferred_qualifications', 'Preferred qualifications')):
            items = detail.get(key) or (j.get(key) if key == 'required_qualifications' else None) or []
            items = [str(x).strip() for x in items if str(x).strip()]
            if items:
                parts.append(heading + ':\n' + '\n'.join('- ' + x for x in items))
        jobs.append(make_job(
            site['platform'], j.get('id') or j.get('docId'), j.get('title', ''),
            f"https://experts.afterquery.com/apply/{j['link']}",
            location='Remote',
            employment_type='Contract',
            pay_text=salary,
            pay_min=min(amounts) if amounts else None,
            pay_max=max(amounts) if amounts else None,
            pay_currency='USD' if amounts and '$' in salary else '',
            pay_unit='hour' if amounts and hourly else '',
            description='\n\n'.join(p for p in parts if p),
            posted_at=j.get('postedDate'),
        ))
    return jobs


def parse_turing(data: dict, site: dict) -> list[dict]:
    """work.turing.com/api/jobs/all (POST {"pageNumber": 1, "pageSize": 500}): public, no login.

    Pay is a maximum ("up to"): maxHourlyRate or maxTaskRate, by paymentModel. "places"
    lists the countries and regions that can apply; none listed means any country.
    Turing's referral links are made one by one per job while logged in, so they come
    from Abdul's browser (refresh bookmark) and are joined in by the site build.
    """
    jobs = []
    for j in data.get('jobs') or []:
        if not isinstance(j, dict) or not j.get('id') or not j.get('title'):
            continue
        model = j.get('paymentModel') or ''
        rate = _number(j.get('maxTaskRate') if model == 'per_task' else j.get('maxHourlyRate'))
        unit = ('task' if model == 'per_task' else 'hour') if rate else ''
        places = [str(p).strip() for p in j.get('places') or [] if str(p).strip()]
        where = 'Remote' if (j.get('locationType') or 'remote') == 'remote' else str(j.get('locationType')).title()
        location = f"{where} (eligible: {', '.join(places)})" if places else where
        skills = [s.get('skillName') for s in j.get('skills') or [] if isinstance(s, dict) and s.get('skillName')]
        description = str(j.get('description') or '')
        if skills:
            description += '<p>Skills: ' + ', '.join(skills) + '</p>'
        created = str(j.get('createdDate') or '')
        jobs.append(make_job(
            site['platform'], j['id'], j['title'], f"https://work.turing.com/jobs?jobId={j['id']}",
            location=location,
            employment_type=str(j.get('engagementType') or '').capitalize(),
            pay_min=None, pay_max=rate, pay_currency='USD' if rate else '', pay_unit=unit,
            description=description,
            posted_at=created.replace(' ', 'T') + 'Z' if re.match(r'\d{4}-\d\d-\d\d \d', created) else created or None,
        ))
    return jobs


def parse_generic(data: Any, site: dict) -> list[dict]:
    """For a platform's own JSON endpoint (found in DevTools).

    sites.json tells it where the list is (items_path) and which key holds
    each field (fields). url_template builds the public URL when the JSON has
    no URL field, e.g. "https://example.com/jobs/{source_id}".
    """
    items = dig(data, site.get('items_path', '')) or []
    f = site.get('fields', {})
    jobs = []
    for item in items:
        def get(name: str) -> Any:
            return dig(item, f[name]) if f.get(name) else None

        sid = get('source_id')
        url = get('url') or site.get('url_template', '{source_id}').format(source_id=sid)
        jobs.append(make_job(
            site['platform'], sid, get('title') or '', url,
            location=get('location') or '',
            employment_type=get('employment_type') or '',
            pay_text=get('pay_text') or '',
            pay_min=get('pay_min'), pay_max=get('pay_max'),
            pay_currency=get('pay_currency') or site.get('pay_currency', ''),
            pay_unit=get('pay_unit') or site.get('pay_unit', ''),
            description=get('description') or '',
            posted_at=get('posted_at'),
        ))
    return jobs


# ---------- page parsers (schema.org JobPosting inside a job's own HTML page) ----------

SCHEMA_PAY_UNITS = {'HOUR': 'hour', 'DAY': 'day', 'WEEK': 'week', 'MONTH': 'month', 'YEAR': 'year'}
LD_JSON = re.compile(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', re.S | re.I)
NEXT_FLIGHT = re.compile(r'self\.__next_f\.push\(\[\d+,\s*("(?:[^"\\]|\\.)*")\]\)', re.S)


def _job_postings(node: Any) -> list[dict]:
    """Every dict with @type JobPosting inside a JSON-LD value (handles lists and @graph)."""
    if isinstance(node, list):
        return [p for item in node for p in _job_postings(item)]
    if not isinstance(node, dict):
        return []
    kind = node.get('@type')
    if kind == 'JobPosting' or (isinstance(kind, list) and 'JobPosting' in kind):
        return [node]
    return _job_postings(node.get('@graph', []))


def next_flight(page: str) -> str:
    """The text of a Next.js App Router page's self.__next_f.push([1, "..."]) chunks, joined."""
    import json

    chunks = []
    for literal in NEXT_FLIGHT.findall(page):
        try:
            chunks.append(json.loads(literal))
        except ValueError:
            continue
    return ''.join(chunks)


def find_object(text: str, marker: str, accept: Callable[[Any], bool], tries: int = 60) -> Any:
    """The first JSON object in text that contains marker and passes accept(), found by walking back to its '{'."""
    import json

    decoder = json.JSONDecoder()
    for hit in re.finditer(marker, text):
        start = hit.start()
        for _ in range(tries):
            start = text.rfind('{', 0, start)
            if start < 0:
                break
            try:
                obj, _end = decoder.raw_decode(text, start)
            except ValueError:
                continue
            if accept(obj):
                return obj
    return None


def find_job_posting(page: str, flight: str | None = None) -> dict | None:
    """schema.org JobPosting from a page: first <script type=application/ld+json>, then Next.js flight data."""
    import json

    for block in LD_JSON.findall(page):
        try:
            found = _job_postings(json.loads(html.unescape(block.strip())))
        except ValueError:
            continue
        if found:
            return found[0]
    flight = next_flight(page) if flight is None else flight
    # <script type="application/ld+json" dangerouslySetInnerHTML={{__html: JSON.stringify(...)}}> arrives as a string.
    for literal in re.findall(r'"__html"\s*:\s*("(?:[^"\\]|\\.)*")', flight):
        try:
            found = _job_postings(json.loads(json.loads(literal)))
        except (ValueError, TypeError):
            continue
        if found:
            return found[0]
    obj = find_object(flight, r'"@type"\s*:\s*"JobPosting"', lambda o: bool(_job_postings(o)))
    return _job_postings(obj)[0] if obj else None


def _names(value: Any) -> list[str]:
    """'India' / {'name': 'India'} / [{'@type': 'Country', 'name': 'India'}, ...] -> ['India', ...]."""
    if isinstance(value, list):
        return [n for v in value for n in _names(v)]
    if isinstance(value, dict):
        address = value.get('address') if isinstance(value.get('address'), dict) else {}
        name = value.get('name') or _country(address.get('addressCountry'))
        return _names(name) if name else []
    return [str(value).strip()] if value not in (None, '') else []


def parse_job_posting(posting: dict, url: str, site: dict) -> dict | None:
    """One schema.org JobPosting -> make_job(). None when the posting says it has expired."""
    valid_through = posting.get('validThrough')
    # sites.json "keep_expired": the site's own list is the judge of what is open (Terac keeps
    # listing opportunities after their JobPosting's validThrough has passed).
    if valid_through and not site.get('keep_expired'):
        try:
            ends = datetime.fromisoformat(str(valid_through).replace('Z', '+00:00'))
            if ends.tzinfo is None:
                ends = ends.replace(tzinfo=timezone.utc)
            if ends < datetime.now(timezone.utc):
                return None
        except ValueError:
            pass

    remote = str(posting.get('jobLocationType', '')).upper() == 'TELECOMMUTE'
    places = []
    locations = posting.get('jobLocation') or []
    for loc in locations if isinstance(locations, list) else [locations]:
        if isinstance(loc, dict) and isinstance(loc.get('address'), dict):
            a = loc['address']
            parts = [a.get('addressLocality'), a.get('addressRegion'), _country(a.get('addressCountry'))]
            places.append(', '.join(p for p in parts if p))
    eligible = _names(posting.get('applicantLocationRequirements'))
    location = 'Remote' if remote else '; '.join(p for p in places if p)
    if eligible:
        location = f"{location} (eligible: {', '.join(eligible)})" if location else ', '.join(eligible)

    salary = posting.get('baseSalary') or {}
    value = salary.get('value') if isinstance(salary, dict) else None
    pay_min = pay_max = None
    unit = ''
    if isinstance(value, dict):
        pay_min = _number(value.get('minValue', value.get('value')))
        pay_max = _number(value.get('maxValue')) or pay_min
        unit = SCHEMA_PAY_UNITS.get(str(value.get('unitText', '')).upper(), str(value.get('unitText', '')).lower())
        # sites.json "default_pay_unit": what a pay figure without unitText means (Terac: a one-time payment).
        if not unit and pay_min:
            unit = site.get('default_pay_unit', '')
    elif value is not None:
        pay_min = pay_max = _number(value)

    kind = posting.get('employmentType') or ''
    if isinstance(kind, list):
        kind = ', '.join(kind)
    identifier = posting.get('identifier')
    if isinstance(identifier, dict):
        identifier = identifier.get('value')
    source_id = identifier or url.rstrip('/').rsplit('/', 1)[-1]

    return make_job(
        site['platform'], source_id, posting.get('title', ''), url,
        location=location,
        employment_type=str(kind).replace('_', ' ').title(),
        pay_min=pay_min, pay_max=pay_max,
        pay_currency=(salary.get('currency') if isinstance(salary, dict) else '') or ('USD' if pay_min else ''),
        pay_unit=unit,
        description=posting.get('description', ''),
        posted_at=posting.get('datePosted'),
    )


def _country(value: Any) -> str:
    if isinstance(value, dict):
        return value.get('name') or ''
    return str(value or '')


def _number(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


def micro1_extras(flight: str) -> dict | None:
    """micro1 post pages also carry the job record itself: status and pay, which the JobPosting leaves out."""
    record = find_object(flight, r'"client_job_id"', lambda o: isinstance(o, dict) and 'job_status' in o)
    return micro1_record_extras(record)


def micro1_record_extras(record: Any) -> dict | None:
    if not isinstance(record, dict):
        return None
    pay_min, pay_max, unit = micro1_pay(record)
    return {'status': str(record.get('job_status') or '').lower(), 'pay_min': pay_min, 'pay_max': pay_max, 'pay_unit': unit}


PAGE_EXTRAS: dict[str, Callable[[str], dict | None]] = {'micro1': micro1_extras}


def parse_jobposting_page(page: str, url: str, site: dict) -> dict | None:
    """A job page -> make_job(), or None when there is no open posting.

    sites.json "page_extras" names a PAGE_EXTRAS reader for data the JobPosting lacks (status, pay).
    """
    flight = next_flight(page)
    posting = find_job_posting(page, flight)
    if not posting:
        return None
    job = parse_job_posting(posting, url, site)
    reader = PAGE_EXTRAS.get(site.get('page_extras', ''))
    return apply_extras(job, reader(flight) if (job and reader) else None)


def apply_extras(job: dict | None, extras: dict | None) -> dict | None:
    """Status and pay from a page's own job record win over the JobPosting."""
    if job and extras:
        if extras.get('status') and extras['status'] != 'open':
            return None
        if extras.get('pay_min') or extras.get('pay_max'):
            job['pay_min'] = extras.get('pay_min')
            job['pay_max'] = extras.get('pay_max')
            job['pay_unit'] = extras['pay_unit']
            job['pay_currency'] = job['pay_currency'] or 'USD'
    return job


def parse_micro1_upload(items: list, site: dict) -> list[dict]:
    """micro1 pages read in Abdul's browser (micro1 blocks cloud servers). Each item is
    {"url", "posting" (the page's JobPosting), "record" (the page's job record)}, so the
    jobs come out exactly as a sitemap crawl of the same pages would make them."""
    jobs = []
    for it in items or []:
        if not isinstance(it, dict) or not isinstance(it.get('posting'), dict) or not it.get('url'):
            continue
        job = apply_extras(parse_job_posting(it['posting'], it['url'], site), micro1_record_extras(it.get('record')))
        if job:
            jobs.append(job)
    return jobs


def parse_babel(data: Any, site: dict) -> list[dict]:
    """www.babel.audio/api/trpc/jobs.getPublicJobs (the list behind babel.audio/jobs): public, no login.

    One call returns every public job with its full description (54 on 13 Dec 2026). Pay is
    per hour of recorded audio ("$7.00/audio hr" on the site). The project's allowedCountries
    (names) or allowedLocales (country codes) say who can apply; none means anyone.
    """
    try:
        items = data[0]['result']['data']['json']
    except (KeyError, IndexError, TypeError):
        items = []
    jobs = []
    for j in items if isinstance(items, list) else []:
        if not isinstance(j, dict) or not j.get('shortName') or not j.get('title') or j.get('isPublic') is False:
            continue
        project = j.get('project') or {}
        places = [str(c) for c in project.get('allowedCountries') or [] if c]
        if not places:
            places = [COUNTRY_NAMES.get(str(c).upper(), str(c)) for c in project.get('allowedLocales') or [] if c]
        location = f"Remote (eligible: {', '.join(dict.fromkeys(places))})" if places else 'Remote'
        rate = _number(j.get('payRate'))
        low = high = rate
        span = j.get('payRateRange')
        if isinstance(span, dict):
            low = _number(span.get('min')) or low
            high = _number(span.get('max')) or high
        language = project.get('languageName')
        description = str(j.get('description') or '').replace('\r', '')
        if language:
            description += f'\n\nLanguage: {language}'
        slug = j['shortName']
        created = str(j.get('createdAt') or '')
        jobs.append(make_job(
            site['platform'], slug, j['title'], f'https://www.babel.audio/jobs/{slug}',
            location=location, employment_type='Contractor',
            pay_min=low, pay_max=high, pay_currency='USD' if rate else '', pay_unit='audio-hour' if rate else '',
            description=markdown_to_text(description),
            posted_at=created.replace(' ', 'T')[:19] + 'Z' if created else None,
        ))
    return jobs


def markdown_to_text(text: str) -> str:
    """Babel writes descriptions in Markdown: drop heading marks and bold stars, keep the lines."""
    text = re.sub(r'^#{1,6}\s*', '', text, flags=re.M)
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    return re.sub(r'^\s*[*-]\s+', '• ', text, flags=re.M)


def parse_outlier(data: dict, site: dict) -> list[dict]:
    """app.outlier.ai/internal/experts/job-board/jobs (POST {}): the list behind app.outlier.ai/opportunities.

    Public, no login; every open job in one call (24 on 13 Dec 2026) with the full description.
    Pay is a maximum ("Up to $25 USD/hr"); allowedCountries lists who can apply.
    """
    jobs = []
    for j in (data or {}).get('jobs') or []:
        if not isinstance(j, dict) or not j.get('id') or not j.get('title'):
            continue
        places = [str(c) for c in j.get('allowedCountries') or [] if c]
        location = f"Remote (eligible: {', '.join(places)})" if places else 'Remote'
        rate = _number(j.get('maxHourlyRateUsd'))
        skills = [str(s) for s in j.get('skillNames') or [] if s]
        description = str(j.get('content') or '')
        if skills:
            description += '<p>Skills: ' + ', '.join(skills) + '</p>'
        jobs.append(make_job(
            site['platform'], j['id'], j['title'], f"https://app.outlier.ai/opportunities/{j['id']}",
            location=location, employment_type='Contractor',
            pay_max=rate, pay_currency='USD' if rate else '', pay_unit='hour' if rate else '',
            description=description, posted_at=j.get('createdAt'),
        ))
    return jobs


RWS_RATE = re.compile(r'(?:Rate|Pay)\s*:\s*(up to|starting at|from)?\s*([\d.,]+)(?:\s*(?:-|\u2013|to)\s*([\d.,]+))?\s*'
                      r'([A-Z]{3}|[$\u20ac\u00a3])?\s*(?:/|per)\s*(hour|hr|task|item|minute|word)', re.I)
CURRENCY_SIGNS = {'$': 'USD', '€': 'EUR', '£': 'GBP'}


def rws_number(text: str) -> float | None:
    """'15,75' (European decimal comma) -> 15.75; '1,200' -> 1200."""
    text = text.strip().rstrip('.,')
    if re.fullmatch(r'\d+,\d{1,2}', text):
        text = text.replace(',', '.')
    return _number(text.replace(',', ''))


def parse_rws(data: list, site: dict) -> list[dict]:
    """api.lever.co/v0/postings/rws (RWS TrainAI on Lever): public job-board API.

    Every posting is a remote TrainAI role (131 on 13 Dec 2026). Lever has no salary field
    here; the rate is written in the text ("Rate: 7 USD/hour"). The posting's country code
    is where contributors must live, so it becomes "Remote (eligible: ...)".
    """
    jobs = []
    for j in data if isinstance(data, list) else []:
        if not isinstance(j, dict) or not j.get('id') or not j.get('text'):
            continue
        cats = j.get('categories') or {}
        lists = ''.join(f"<h3>{l.get('text', '')}</h3>{l.get('content', '')}" for l in j.get('lists') or []
                        if isinstance(l, dict))
        description = (j.get('opening') or '') + (j.get('descriptionBody') or j.get('description') or '') \
            + lists + (j.get('additional') or '')
        plain = clean_text(description)
        pay_min = pay_max = None
        currency = unit = ''
        m = RWS_RATE.search(plain)
        if m:
            unit = {'hr': 'hour', 'item': 'task'}.get(m.group(5).lower(), m.group(5).lower())
            if unit in ('hour', 'task'):
                low = rws_number(m.group(2))
                high = rws_number(m.group(3)) if m.group(3) else low
                qualifier = (m.group(1) or '').lower()
                pay_min, pay_max = (None, high) if qualifier == 'up to' else (low, None) if qualifier else (low, high)
                sign = (m.group(4) or 'USD').upper()
                currency = CURRENCY_SIGNS.get(sign, sign)
            else:
                unit = ''
        country = COUNTRY_NAMES.get(str(j.get('country') or '').upper(), '')
        title = re.sub(r'\s+', ' ', j['text']).strip()
        pool = 'talent pool' in title.lower() or title.startswith('*')
        anywhere = re.search(r'Location:\s*Remote anywhere', plain, re.I)
        location = f'Remote (eligible: {country})' if country and not pool and not anywhere else 'Remote'
        jobs.append(make_job(
            site['platform'], j['id'], title.lstrip('*').strip(), j.get('hostedUrl') or f"https://jobs.lever.co/rws/{j['id']}",
            location=location, employment_type=cats.get('commitment', ''),
            pay_min=pay_min, pay_max=pay_max, pay_currency=currency, pay_unit=unit,
            description=description, posted_at=j.get('createdAt'),
        ))
    return jobs

REMO_RANGE = re.compile(r'\$\s*(\d[\d,.]*)(?:\s*(?:-|–|to)\s*\$?\s*(\d[\d,.]*))?')


def remo_pay(text: str) -> tuple[float | None, float | None, str]:
    """Remo's compensation is free text: "$30-60/hr", "USD $50-120 per hour, adjusted by country",
    "Up to USD $125 per hour", "$20-25/accepted hour of conversation". Hourly figures only;
    anything else stays as text."""
    m = REMO_RANGE.search(text or '')
    if not m or not re.search(r'/\s*(?:accepted\s+)?h(?:ou)?r|per\s+hour|hourly', text, re.I):
        return None, None, ''
    low = _number(m.group(1).replace(',', ''))
    high = _number(m.group(2).replace(',', '')) if m.group(2) else low
    if re.search(r'up to', text[:m.start() + 3], re.I):
        return None, high, 'hour'
    return low, high, 'hour'


def parse_remo(data: list, site: dict) -> list[dict]:
    """www.rex.zone/get-open-opportunities: the public list behind rex.zone/open-opportunities.

    One call returns every open role (32 on 13 Dec 2026) with description, requirements,
    free-text compensation and the countries that can apply (["ALL"] means anywhere).
    """
    jobs = []
    for j in data if isinstance(data, list) else []:
        if not isinstance(j, dict) or not j.get('jobId') or not j.get('jobTitle'):
            continue
        countries = [str(c) for c in j.get('countries') or [] if c and str(c).upper() != 'ALL']
        location = f"Remote (eligible: {', '.join(countries)})" if countries else 'Remote'
        comp = clean_text(str(j.get('compensation') or ''))
        low, high, unit = remo_pay(comp)
        parts = [str(j.get('jobDescription') or ''), str(j.get('requirements') or '')]
        if comp:
            parts.append('Compensation: ' + comp)
        skills = [str(s.get('name') if isinstance(s, dict) else s) for s in j.get('skills') or [] if s]
        if skills:
            parts.append('Skills: ' + ', '.join(skills))
        jobs.append(make_job(
            site['platform'], j['jobId'], j['jobTitle'], f"https://www.rex.zone/open-opportunities/{j['jobId']}",
            location=location, employment_type='Contractor',
            pay_text='' if unit else comp[:120],
            pay_min=low, pay_max=high, pay_currency='USD' if unit else '', pay_unit=unit,
            description=markdown_to_text('\n\n'.join(p for p in parts if p.strip())),
            posted_at=j.get('publishTime'),
        ))
    return jobs


TELUS_UNITS = {'per_hour': 'hour', 'per_unit': 'task'}


def telus_place(name: str) -> str:
    name = (name or '').strip()
    if not name or name.lower() in ('global', 'worldwide'):
        return 'Remote'
    if name.islower() or '_' in name:  # regions come as 'europe', 'north_america'
        name = name.replace('_', ' ').title()
    return f'Remote (eligible: {name})'


def parse_telus(data: dict, site: dict) -> list[dict]:
    """api.telusinternational.ai/apapi/v1/jobs-entry/list-job-posts (POST): the public list behind
    telusinternational.ai/opportunities (15 roles on 13 Dec 2026). The list has pay and country
    but no description; telus_detail reads each job's public record (sites.json "detail_url")."""
    jobs = []
    for j in (data or {}).get('data') or []:
        if not isinstance(j, dict) or not j.get('id') or not j.get('title'):
            continue
        comp = j.get('compensation') or {}
        unit = TELUS_UNITS.get(comp.get('unit') or '', '')
        low = _number(comp.get('amount'))
        high = _number(comp.get('max_amount')) or low
        jobs.append(make_job(
            site['platform'], j['id'], j['title'], f"https://www.telusinternational.ai/cmp/public/jobs/available/{j['id']}",
            location=telus_place(j.get('hiring_country') or ''), employment_type='Freelance',
            pay_min=low, pay_max=high, pay_currency=(comp.get('currency') or 'USD') if low else '', pay_unit=unit if low else '',
            posted_at=j.get('ctime'),
        ))
    return jobs


def telus_detail(job: dict, data: dict, site: dict) -> dict:
    """jobs-entry/job-posts/{id}/public: description, how to qualify and the country."""
    d = data.get('data', data) if isinstance(data, dict) else {}
    country = (d.get('country') or {}).get('name') if isinstance(d.get('country'), dict) else ''
    region = (d.get('region') or {}).get('name') if isinstance(d.get('region'), dict) else ''
    place = 'Remote' if d.get('is_global') else telus_place(country or region or '')
    if place == 'Remote' and not d.get('is_global'):
        place = job['location']
    description = (d.get('description') or '')
    if d.get('qualification_path'):
        description += '<h3>How to qualify</h3>' + d['qualification_path']
    language = (d.get('language') or {}).get('name') if isinstance(d.get('language'), dict) else ''
    if language:
        description += f'<p>Language: {language}</p>'
    comp = d.get('compensation') or {}
    low = _number(comp.get('amount')) or job['pay_min']
    high = _number(comp.get('amount_max_range')) or job['pay_max'] or low
    return make_job(
        site['platform'], job['source_id'], d.get('title') or job['title'], job['url'],
        location=place, employment_type=job['employment_type'],
        pay_min=low, pay_max=high, pay_currency=job['pay_currency'], pay_unit=job['pay_unit'],
        description=description, posted_at=job['posted_at'],
    )

US_STATES = {'alabama', 'alaska', 'arizona', 'arkansas', 'california', 'colorado', 'connecticut', 'delaware', 'florida',
             'georgia', 'hawaii', 'idaho', 'illinois', 'indiana', 'iowa', 'kansas', 'kentucky', 'louisiana', 'maine',
             'maryland', 'massachusetts', 'michigan', 'minnesota', 'mississippi', 'missouri', 'montana', 'nebraska',
             'nevada', 'new hampshire', 'new jersey', 'new mexico', 'new york', 'north carolina', 'north dakota', 'ohio',
             'oklahoma', 'oregon', 'pennsylvania', 'rhode island', 'south carolina', 'south dakota', 'tennessee', 'texas',
             'utah', 'vermont', 'virginia', 'washington', 'west virginia', 'wisconsin', 'wyoming', 'washington d.c',
             'washington d.c.', 'district of columbia'}
INNODATA_STAFF = re.compile(r'development|research|human resources|sales|marketing|finance', re.I)


def innodata_country(place: str) -> str:
    """'Remote - Indiana' -> 'United States', 'Remote - Canada' -> 'Canada'."""
    p = re.sub(r'^(remote|hybrid|in office)\s*-\s*', '', place.strip(), flags=re.I).strip().rstrip('.')
    last = p.split(',')[-1].strip().lower()
    if p.lower() in US_STATES or last in US_STATES or p.lower() in ('united states', 'usa', 'us'):
        return 'United States'
    return p


def parse_innodata(data: dict, site: dict) -> list[dict]:
    """boards-api.greenhouse.io/v1/boards/innodatainc/jobs?content=true (Innodata on Greenhouse).

    Innodata posts the same contributor role once per US state ("Generative AI Associate -
    Flexible Hours" about 60 times on 14 Dec 2026), so postings are merged by title and their
    places become the countries that can apply. Staff roles (research, product, sales,
    recruiting, office or hybrid jobs, or a yearly salary) are left out: this site lists
    contributor work. Pay is read from "The expected hourly salary range ... is $15 p/hour".
    """
    groups: dict[str, dict] = {}
    for j in (data or {}).get('jobs') or []:
        title = re.sub(r'\s+', ' ', j.get('title') or '').strip()
        place = re.sub(r'\s+', ' ', (j.get('location') or {}).get('name') or '').strip()
        depts = ' '.join(d.get('name', '') for d in j.get('departments') or [])
        text = clean_text(html.unescape(j.get('content') or ''))
        if not title or INNODATA_STAFF.search(depts) or re.match(r'(in office|hybrid)\b', place, re.I) \
                or re.search(r'annually|per year|p/year|/year\b', text, re.I):
            continue
        g = groups.setdefault(title.lower(), {'job': j, 'title': title, 'places': [], 'text': text, 'ids': []})
        country = innodata_country(place)
        if country and country not in g['places']:
            g['places'].append(country)
        g['ids'].append(j.get('id'))
    jobs = []
    for g in groups.values():
        j, text = g['job'], g['text']
        m = re.search(r'salary range for this position is\s*(up to\s*)?\$\s?([\d.,]+)\s*(?:(?:-|\u2013|to)\s*\$?\s?([\d.,]+))?\s*'
                      r'(USD|CAD)?\s*(?:p/hour|per hour|/hour|an hour)', text, re.I)
        low = high = None
        currency = unit = ''
        if m:
            low = None if m.group(1) else _number(m.group(2).replace(',', ''))
            high = _number((m.group(3) or m.group(2)).replace(',', ''))
            currency, unit = (m.group(4) or 'USD').upper(), 'hour'
        places = g['places'] or ['United States']
        location = 'Remote (eligible: ' + ', '.join(places) + ')'
        description = j.get('content') or ''
        if len(g['ids']) > 1:
            description = html.unescape(description) + f'<p>Posted for {len(g["ids"])} locations; one listing shown here.</p>'
        jobs.append(make_job(
            site['platform'], j.get('id'), g['title'], j.get('absolute_url', ''),
            location=location, employment_type='Contractor',
            pay_min=low, pay_max=high, pay_currency=currency, pay_unit=unit,
            description=description, posted_at=j.get('first_published') or j.get('updated_at'),
        ))
    return jobs


# ---------- Welo Data (Lever board weloglobal) ----------

# Welo Global's Lever board mixes Welo Data's AI work with Welocalize's translation, testing and
# office jobs. These teams are the AI-training ones.
WELO_TEAMS = {'AI Service General Application', 'Data Validation', 'Data Annotation', 'Data Collection',
              'Subject Matter Expert', 'AI Operations'}
LEVER_PAY_UNITS = {'per-hour-wage': 'hour', 'per-year-salary': 'year', 'per-month-salary': 'month',
                   'per-week-wage': 'week', 'per-day-wage': 'day', 'one-time': 'one-time'}


def parse_welo(data: list, site: dict) -> list[dict]:
    """api.lever.co/v0/postings/weloglobal: Welo Data's AI roles on the Welo Global Lever board.

    Kept: postings in WELO_TEAMS that are remote and not full-time staff jobs (about 280 of 447
    on 19 Dec 2026; most are "AI Trainers Network - <language>"). Left out: on-site annotation
    labs in the US and full-time office roles. About half carry an hourly rate in salaryRange.
    The posting country is where applicants must live.
    """
    jobs = []
    for j in data if isinstance(data, list) else []:
        if not isinstance(j, dict) or not j.get('id') or not j.get('text'):
            continue
        cats = j.get('categories') or {}
        commitment = str(cats.get('commitment') or '')
        if cats.get('team') not in WELO_TEAMS or j.get('workplaceType') == 'onsite' \
                or re.match(r'full[ -]?time$', commitment.strip(), re.I):
            continue
        lists = ''.join(f"<h3>{l.get('text', '')}</h3>{l.get('content', '')}" for l in j.get('lists') or []
                        if isinstance(l, dict))
        description = (j.get('opening') or '') + (j.get('descriptionBody') or j.get('description') or '') \
            + lists + (j.get('additional') or '')
        salary = j.get('salaryRange') or {}
        unit = LEVER_PAY_UNITS.get(str(salary.get('interval') or ''), '')
        country = COUNTRY_NAMES.get(str(j.get('country') or '').upper(), '')
        place = str(cats.get('location') or '')
        anywhere = 'worldwide' in place.lower()
        location = f'Remote (eligible: {country})' if country and not anywhere else 'Remote'
        title = re.sub(r'\s+', ' ', j['text']).strip().lstrip('*').strip()
        jobs.append(make_job(
            site['platform'], j['id'], title, j.get('hostedUrl') or f"https://jobs.lever.co/weloglobal/{j['id']}",
            location=location, employment_type=commitment or 'Freelance',
            pay_min=_number(salary.get('min')) if unit else None,
            pay_max=_number(salary.get('max')) if unit else None,
            pay_currency=(salary.get('currency') or '') if unit else '', pay_unit=unit,
            description=description, posted_at=j.get('createdAt'),
        ))
    return jobs


# ---------- Aurora Studio (Lionbridge) ----------

# Places Lionbridge lists beside "Georgia" when it means the US state.
AURORA_US = {'Alabama', 'Arizona', 'California', 'Detroit', 'New York'}


def parse_aurora(data: list, site: dict) -> list[dict]:
    """api.eu.lever.co/v0/postings/lionbridge: the projects on ai-opportunities.lionbridge.com, done in Aurora Studio.

    Every posting is remote AI data work (38 on 28 Dec 2026), most with a rate in salaryRange.
    allLocations holds every place that can apply; "OPEN TO ALL LOCATIONS" among them means anywhere.
    """
    jobs = []
    for j in data if isinstance(data, list) else []:
        if not isinstance(j, dict) or not j.get('id') or not j.get('text'):
            continue
        cats = j.get('categories') or {}
        salary = j.get('salaryRange') or {}
        unit = LEVER_PAY_UNITS.get(str(salary.get('interval') or ''), '')
        places = cats.get('allLocations') or []
        if AURORA_US & set(places):
            places = ['United States' if p in AURORA_US or p == 'Georgia' else p for p in places]
        anywhere = not places or 'OPEN TO ALL LOCATIONS' in places
        jobs.append(make_job(
            site['platform'], j['id'], re.sub(r'\s+', ' ', j['text']), j['hostedUrl'],
            location='Remote' if anywhere else f"Remote (eligible: {', '.join(dict.fromkeys(places))})",
            employment_type=cats.get('commitment') or 'Freelance',
            pay_min=_number(salary.get('min')) if unit else None,
            pay_max=_number(salary.get('max')) if unit else None,
            pay_currency=(salary.get('currency') or '') if unit else '', pay_unit=unit,
            description=j.get('description', ''), posted_at=j.get('createdAt'),
        ))
    return jobs


# ---------- SME Careers (SuperAnnotate) ----------

SME_PAY_UNITS = {**PAY_PERIODS, 'per_task': 'task'}


def parse_sme(data: dict, site: dict) -> list[dict]:
    """api.sme.careers/v1/jobs/paginated/open (the list behind sme.careers/jobs): public, no login.

    100 jobs a page at most (277 open on 19 Dec 2026, so sites.json asks for several pages; a page
    past the end comes back empty). Each job has its description, responsibilities,
    requirements, pay range and the countries that can apply. There are no job pages and no
    posted date: the link is the job's apply page, sme.careers/apply?jobId=<externalKey>.
    """
    jobs = []
    for j in (data or {}).get('data') or []:
        if not isinstance(j, dict) or not j.get('title') or not (j.get('externalKey') or j.get('jobPostingId')):
            continue
        key = j.get('externalKey') or j['jobPostingId']
        places = [str(c.get('name') or c.get('countryCode')) for c in j.get('countries') or []
                  if isinstance(c, dict) and (c.get('name') or c.get('countryCode'))]
        places = [p.replace('The United States', 'United States') for p in places]
        mode = str(j.get('workLocation') or 'remote')
        where = 'Remote' if mode == 'remote' else mode.replace('_', ' ').title()
        location = f"{where} (eligible: {', '.join(places)})" if places else where
        parts = [f"<p>{html.escape(str(j.get('description') or ''))}</p>"]
        for label, field in (('Responsibilities', 'responsibilities'), ('Requirements', 'requirements')):
            items = [str(x) for x in j.get(field) or [] if x]
            if items:
                parts.append(f'<h3>{label}</h3><ul>' + ''.join(f'<li>{html.escape(x)}</li>' for x in items) + '</ul>')
        skills = [str(s.get('name')) for s in j.get('skills') or [] if isinstance(s, dict) and s.get('name')]
        if skills:
            parts.append('<p>Skills: ' + html.escape(', '.join(skills)) + '</p>')
        unit = SME_PAY_UNITS.get(str(j.get('payUnit') or ''), '')
        low, high = _number(j.get('rateMin')), _number(j.get('rateMax'))
        jobs.append(make_job(
            site['platform'], key, j['title'], f'https://sme.careers/apply?jobId={key}',
            location=location,
            employment_type=str(j.get('employmentType') or '').replace('_', ' ').title(),
            pay_min=low, pay_max=high, pay_currency=(j.get('currencyCode') or '') if (low or high) else '',
            pay_unit=unit if (low or high) else '',
            description=''.join(parts),
        ))
    return jobs


ONEFORMA_PAY = re.compile(r'(?:US\$|\$)\s*(\d[\d,]*(?:\.\d+)?)(?:\s*(?:USD)?\s*(?:-|\u2013|to)\s*(?:US\$|\$)?\s*(\d[\d,]*(?:\.\d+)?))?')
ONEFORMA_UNITS = ((r'per audio hour', 'audio-hour'), (r'per hour|an hour|hourly', 'hour'),
                  (r'upon completion|per session|completed .*session|one-time', 'one-time'),
                  (r'for each|per (?:approved|accepted|task|email|message|asset)|per task', 'task'))


def oneforma_pay(text: str) -> dict:
    """'$9.20 USD per hour.' / 'Pay: US$0.20 to US$2.00 for each accepted text message' -> make_job pay fields.
    A sentence without a figure ('Paid per hour, in USD.') is kept as pay_text."""
    text = (text or '').strip()
    if not text:
        return {}
    m = ONEFORMA_PAY.search(text)
    if not m:
        return {'pay_text': text[:200]}
    low = rws_number(m.group(1))
    high = rws_number(m.group(2)) if m.group(2) else low
    unit = next((u for pattern, u in ONEFORMA_UNITS if re.search(pattern, text, re.I)), '')
    return {'pay_min': low, 'pay_max': high, 'pay_currency': 'USD', 'pay_unit': unit,
            'pay_text': '' if unit else text[:200]}


def parse_oneforma(data: list, site: dict) -> list[dict]:
    """www.oneforma.com/wp-json/wp/v2/job (WordPress "job" posts, the list behind oneforma.com/projects): public.

    One call (per_page=100) returns every open project (30 on 19 Dec 2026) with its full text;
    _embed=wp:term adds the names of its countries, languages and project type. Pay is a
    sentence under "Compensation" or after "Pay:" in the text ("$9.20 USD per hour.",
    "US$0.20 to US$2.00 for each accepted text message"); many say only "Paid per hour, in USD".
    """
    jobs = []
    for j in data if isinstance(data, list) else []:
        if not isinstance(j, dict) or not j.get('link') or not (j.get('title') or {}).get('rendered'):
            continue
        terms: dict[str, list[str]] = {}
        for group in (j.get('_embedded') or {}).get('wp:term') or []:
            for t in group or []:
                if isinstance(t, dict) and t.get('name'):
                    terms.setdefault(t.get('taxonomy', ''), []).append(html.unescape(str(t['name'])))
        places = [c for c in terms.get('country', []) if c.lower() != 'remote']
        location = f"Remote (eligible: {', '.join(dict.fromkeys(places))})" if places else 'Remote'
        body = str((j.get('content') or {}).get('rendered') or '')
        text = clean_text(body)
        pay_line = re.search(r'(?:^|\n)Compensation\n+(.+)', text) or re.search(r'(?:^|\n)Pay:\s*(.+)', text)
        pay = oneforma_pay(pay_line.group(1) if pay_line else '')
        extra = []
        apply = [a.get('language') for a in ((j.get('acf') or {}).get('apply_job') or []) if isinstance(a, dict) and a.get('language')]
        if apply:
            extra.append('<p>Open for: ' + html.escape(', '.join(dict.fromkeys(apply))) + '</p>')
        kinds = terms.get('job_type', [])
        if kinds:
            extra.append('<p>Project type: ' + html.escape(', '.join(kinds)) + '</p>')
        jobs.append(make_job(
            site['platform'], j.get('id') or j.get('slug'), j['title']['rendered'], j['link'],
            location=location, employment_type='Freelance', description=body + ''.join(extra),
            posted_at=(str(j['date_gmt']) + 'Z') if j.get('date_gmt') else None, **pay,
        ))
    return jobs


SOVRANO_CODES = {'US': 'United States', 'CA': 'Canada', 'UK': 'United Kingdom', 'AU': 'Australia', 'IE': 'Ireland',
                 'EU': 'European Union', 'TR': 'Turkey', 'USA': 'United States', 'AUS': 'Australia'}


def sovrano_location(j: dict) -> str:
    """'Remote (US, CA, UK, AU, IE)' -> 'Remote (eligible: United States, Canada, ...)'. When the location
    only counts countries ('18 approved countries'), the requirement 'Based in one of our approved
    countries (Argentina, ...)' names them."""
    raw = str(j.get('location') or 'Remote').strip()
    where, _, inside = raw.partition('(')
    where = where.strip() or 'Remote'
    places = []
    if inside and not re.search(r'\d', inside):
        places = [SOVRANO_CODES.get(p.strip(), p.strip()) for p in re.split(r',', inside.rstrip(') ')) if p.strip()]
    else:
        for req in j.get('requirements') or []:
            m = re.search(r'approved countries\s*\(([^)]*)\)', str(req))
            if m:
                places = [p.strip() for p in re.split(r',|\band\b', m.group(1)) if p.strip()]
                break
    return f"{where} (eligible: {', '.join(dict.fromkeys(places))})" if places else raw


def parse_sovrano(data: dict, site: dict) -> list[dict]:
    """Sovrano AI's public opportunity list (tRPC job.publicListPlatform, behind app.sovrano.ai/opportunities).

    One GET with no input returns every listing (59 on 19 Dec 2026), closed ones too: only status
    "published" is kept (38). Each has the full role text, pay range (USD or EUR, per hour), weekly
    hours and the countries that can apply. There are no job pages: the link opens the list with that
    job, app.sovrano.ai/opportunities?jobId=<id>.
    """
    items = ((data or {}).get('result') or {}).get('data') if isinstance(data, dict) else None
    jobs = []
    for j in items if isinstance(items, list) else []:
        if not isinstance(j, dict) or not j.get('id') or not j.get('title') or j.get('status') != 'published':
            continue
        parts = [f"<p>{html.escape(str(j.get('description') or ''))}</p>"]
        if j.get('aboutRole'):
            parts.append(f"<h3>About the role</h3><p>{html.escape(str(j['aboutRole']))}</p>")
        for label, field in (('What you will do', 'keyResponsibilities'), ('Requirements', 'requirements'),
                             ('Ideal qualifications', 'idealQualifications'), ('Nice to have', 'niceToHave'),
                             ('What success looks like', 'whatSuccessLooksLike')):
            value = j.get(field)
            items_ = value if isinstance(value, list) else str(value or '').split('\n')
            items_ = [str(x).strip() for x in items_ if str(x).strip()]
            if items_:
                parts.append(f'<h3>{label}</h3><ul>' + ''.join(f'<li>{html.escape(x)}</li>' for x in items_) + '</ul>')
        if j.get('skills'):
            parts.append('<p>Skills: ' + html.escape(', '.join(str(s) for s in j['skills'])) + '</p>')
        hours = j.get('weeklyHoursMin')
        if hours:
            parts.append(f'<p>At least {hours} hours a week.</p>')
        if j.get('contractPaymentTerms'):
            parts.append(f"<h3>Pay and contract</h3><p>{html.escape(str(j['contractPaymentTerms']))}</p>")
        low, high = _number(j.get('salaryMin')), _number(j.get('salaryMax'))
        paid = bool(low or high)
        created = str(j.get('createdAt') or '')
        jobs.append(make_job(
            site['platform'], j['id'], j['title'], f"https://app.sovrano.ai/opportunities?jobId={j['id']}",
            location=sovrano_location(j), employment_type=str(j.get('jobType') or ''),
            pay_min=low, pay_max=high or low, pay_currency=(j.get('salaryCurrency') or '') if paid else '',
            pay_unit=(j.get('salaryType') or '') if paid else '',
            description=''.join(parts),
            posted_at=created.replace(' ', 'T')[:19] + 'Z' if created else None,
        ))
    return jobs


# Data uploaded from Abdul's browser (n8n "browser refresh"), by site name.
UPLOAD_PARSERS: dict[str, Callable[[Any, dict], list[dict]]] = {
    'micro1': parse_micro1_upload,
    'afterquery': lambda data, site: parse_afterquery(data if isinstance(data, dict) else {}, site),
}


VETTO_UNITS = {'HOURLY': 'hour', 'PER_PACKAGE': 'task'}


def parse_vetto(data: dict, site: dict) -> list[dict]:
    """api.vetto.ai/public/opportunities: the public list behind work.vetto.ai/opportunities (14 on 30 Dec
    2026). It has only a short text; vetto_detail reads each job's public record (sites.json "detail_url")."""
    jobs = []
    for o in data['data']:
        pay = o.get('remuneration') or {}
        low = _number(pay.get('min_value')) or None  # 0 means "to be discussed"
        jobs.append(make_job(
            site['platform'], o['id'], o['title'], f"https://work.vetto.ai/opportunities/{o['id']}",
            location='Remote', employment_type='Freelance',
            pay_min=low, pay_max=_number(pay.get('max_value')) or low, pay_currency=pay.get('currency') or '' if low else '',
            pay_unit=VETTO_UNITS.get(pay.get('unit') or '', '') if low else '',
            description=o.get('short_description') or '', posted_at=o.get('created_at'),
        ))
    return jobs


def vetto_detail(job: dict, data: dict, site: dict) -> dict:
    """The full text: description, who can apply, then the sections some jobs have (steps, requirements, pay)."""
    d = data.get('data', data)
    parts = [job['description'], d.get('long_description')]
    if d.get('who_can_apply'):
        parts += ['Who can apply', d['who_can_apply']]
    for section in d.get('about_project_sections') or []:
        body = [t for b in section.get('blocks') or [] for x in (b, *(b.get('items') or [])) for t in (x.get('title'), x.get('body')) if t]
        if body:
            parts += [section.get('title'), *body]
    text = clean_text(markdown_to_text('\n\n'.join(p.strip() for p in parts if p)))
    return {**job, 'description': text, 'content_hash': hashlib.sha1(text.encode()).hexdigest()}


JSON_PARSERS: dict[str, Callable[[Any, dict], list[dict]]] = {
    'greenhouse': parse_greenhouse,
    'lever': parse_lever,
    'ashby': parse_ashby,
    'mercor': parse_mercor,
    'meridial_marketplace': parse_meridial_marketplace,
    'micro1': parse_micro1,
    'afterquery': parse_afterquery,
    'turing': parse_turing,
    'babel': parse_babel,
    'outlier': parse_outlier,
    'rws': parse_rws,
    'remo': parse_remo,
    'welo': parse_welo,
    'aurora': parse_aurora,
    'sme': parse_sme,
    'oneforma': parse_oneforma,
    'sovrano': parse_sovrano,
    'telus': parse_telus,
    'innodata': parse_innodata,
    'vetto': parse_vetto,
    'generic': parse_generic,
}


DA_KEEP = ('Overview', 'What you\u2019ll actually do', "What you'll actually do", 'Roles this fits',
           'What we look for', 'Compensation')


def parse_dataannotation_page(page: str, url: str, site: dict) -> dict | None:
    """A dataannotation.tech/job-board/<role> page -> make_job().

    The pages are evergreen role descriptions (no posted date). Only the role's own
    sections are kept; "How it works", "About DataAnnotation", "Similar roles" and the
    live "hired recently" counters are left out, so the description (and its hash)
    only changes when the role itself changes. The side panel gives the top hourly rate
    ("Hourly rate up to $150+ / hour"), location, commitment and type.
    """
    from bs4 import BeautifulSoup  # crawlee[beautifulsoup] installs it

    soup = BeautifulSoup(page, 'html.parser')
    h1 = soup.find('h1')
    title = h1.get_text(' ', strip=True) if h1 else ''
    if not title:
        return None
    parts = []
    for section in soup.select('article section.rd-section'):
        h2 = section.find('h2')
        heading = h2.get_text(' ', strip=True) if h2 else ''
        if heading not in DA_KEEP:
            continue
        lines = []
        for el in section.find_all(['p', 'li']):
            text = el.get_text(' ', strip=True)
            if text:
                lines.append(('- ' if el.name == 'li' else '') + text)
        if lines:
            parts.append(heading.replace('\u2019', "'") + ':\n' + '\n'.join(lines))
    rail = {}
    aside = soup.select_one('aside.rail')
    if aside:
        for row in aside.select('.rail-row'):
            cells = [c.get_text(' ', strip=True) for c in row.find_all('span')]
            if len(cells) >= 2:
                rail[cells[0].lower()] = cells[1]
        rate = aside.select_one('.rail-rate')
        label = aside.select_one('.rail-label')
        if rate:
            rail['rate'] = (label.get_text(' ', strip=True) + ' ' if label else '') + rate.get_text(' ', strip=True)
    rate_text = rail.get('rate', '')
    amounts = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', rate_text.replace(',', ''))]
    up_to = 'up to' in rate_text.lower()
    slug = url.rstrip('/').rsplit('/', 1)[-1]
    commitment = ', '.join(v for v in (rail.get('commitment'), rail.get('type')) if v)
    return make_job(
        site['platform'], slug, title, url,
        location=rail.get('location', 'Remote'),
        employment_type=rail.get('type', 'Independent contractor'),
        pay_text=re.sub(r'\s+', ' ', rate_text).strip().capitalize() if rate_text else '',
        pay_min=None if up_to else (min(amounts) if amounts else None),
        pay_max=max(amounts) if amounts else None,
        pay_currency='USD' if amounts and '$' in rate_text else '',
        pay_unit='hour' if amounts and 'hour' in rate_text.lower() else '',
        description='\n\n'.join(parts) + (f'\n\nCommitment: {commitment}' if commitment else ''),
    )


HANDSHAKE_CHIP = re.compile(r"^(apply now|up to .*|\$.*|depending on the project|[a-z.' ]+'s|postdocs?|remote|hybrid|on-?site|"
                            r"part-time|full-time|flexible hours|.*eligible)$", re.I)


def parse_handshake_page(page: str, url: str, site: dict) -> dict | None:
    """joinhandshake.com/ai/opportunities/<role> (a Framer page, no JobPosting).

    Under the title come short tags (Apply now, "Up to $80/hr", degrees, Remote, Part-time...),
    then the role's sections until "The application process", which is the same on every page.
    The Handshake job id comes from the page's apply link (hai_job_id).
    """
    soup = BeautifulSoup(page, 'html.parser')
    h1 = soup.find('h1')
    title = h1.get_text(' ', strip=True) if h1 else ''
    if not title:
        return None
    lines = []
    for el in h1.find_all_next(['h2', 'h3', 'h4', 'h5', 'h6', 'p', 'li']):
        if el.find(['p', 'li', 'h2', 'h3', 'h4', 'h5', 'h6']):
            continue
        text = el.get_text(' ', strip=True)
        if not text:
            continue
        if text.lower() == 'the application process':
            break
        lines.append(text)
    chips = []
    while lines and HANDSHAKE_CHIP.match(lines[0]):
        chips.append(lines.pop(0))
    if not lines:
        return None
    parts = []
    for line in lines:
        heading = len(line.split()) <= 6 and not line.rstrip().endswith(('.', ':', '!', '?'))
        parts.append(f'<h3>{html.escape(line)}</h3>' if heading else f'<p>{html.escape(line)}</p>')
    pay = next((c for c in chips if '$' in c), '')
    amounts = [float(x) for x in re.findall(r'\d+(?:\.\d+)?', pay.replace(',', ''))]
    hourly = bool(re.search(r'/\s*(hr|hour)', pay, re.I))
    found = re.search(r'hai_job_id(?:%3D|=)(\d+)', page)
    kinds = [c for c in chips if c.lower() in ('part-time', 'full-time')]
    places = [c for c in chips if c.lower() in ('remote', 'hybrid', 'on-site', 'onsite')]
    return make_job(
        site['platform'], found.group(1) if found else url.rstrip('/').rsplit('/', 1)[-1], title, url.rstrip('/'),
        location=places[0] if places else '',
        employment_type=kinds[0] if kinds else 'Contract',
        pay_text=pay,
        pay_min=None if pay.lower().startswith('up to') else (min(amounts) if amounts else None),
        pay_max=max(amounts) if amounts else None,
        pay_currency='USD' if amounts and '$' in pay else '',
        pay_unit='hour' if amounts and hourly else '',
        description=''.join(parts),
    )


def parse_workada_page(page: str, url: str, site: dict) -> dict | None:
    """workada.com/opportunities/<id>. The JobPosting holds only the first section, so the text comes from
    the page, up to its application form. Jobs that share a title get their one field added
    ("Life Sciences Research Advisor (Neuroscience)"), and pay per task is read from the text."""
    posting = find_job_posting(page, next_flight(page))
    main = BeautifulSoup(page, 'html.parser').find('main')
    if not posting or not main:
        return None
    for node in main.select('#role-apply, header, button'):
        node.decompose()
    text = main.get_text(' ', strip=True)
    field = re.search(r"If your PhD is in (?:an? )?([A-Z][\w ]+), there's", text)
    if field:
        posting['title'] += f' ({field.group(1)})'
    task = re.search(r'\$([\d,.]+) for every accepted Task', text)
    if task and not posting.get('baseSalary'):
        posting['baseSalary'] = {'currency': 'USD', 'value': {'value': rws_number(task.group(1)), 'unitText': 'TASK'}}
    return parse_job_posting({**posting, 'description': str(main)}, url, site)


PAGE_PARSERS: dict[str, Callable[[str, str, dict], dict | None]] = {
    'dataannotation': parse_dataannotation_page,
    'handshake': parse_handshake_page,
    'workada': parse_workada_page,
    'jobposting': parse_jobposting_page,
}

# JSON sites whose list lacks details: one extra request per job (sites.json "detail_url").
DETAIL_PARSERS: dict[str, Callable[[dict, Any, dict], dict]] = {'meridial_marketplace': meridial_marketplace_detail, 'telus': telus_detail,
                                                                 'vetto': vetto_detail}
