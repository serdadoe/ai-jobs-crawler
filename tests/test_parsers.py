"""Each platform's reader against a small saved copy of its own public data (tests/samples, 24-30 Dec 2026).

The samples are real listings with the long texts cut short. A few are written by hand in the site's
format: afterquery.json (the site refused a second visit), the last two micro1 items and the second
ashby item.

Run: python -m unittest discover tests
"""
import json
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

from crawler import aligned, alignerr, appen, atlas, begun, braintrust, imerit, mindrift, parsers, rise, rustlabs, transperfect

SAMPLES = Path(__file__).parent / 'samples'


def data(name):
    return json.loads((SAMPLES / f'{name}.json').read_text(encoding='utf-8'))


def page(name):
    return (SAMPLES / f'{name}.html').read_text(encoding='utf-8')


def pay(job):
    return job['pay_min'], job['pay_max'], job['pay_currency'], job['pay_unit']


# parser name -> for each job it must return: title, location, pay (min, max, currency, unit), posted date
LISTS = {
    'ashby': [
        ('Brand Designer', 'Mountain View HQ', (None, None, '', ''), '2026-06-18'),
        ('Example project', 'Remote (eligible: United States)', (None, None, '', ''), '2026-12-01')],
    'mercor': [
        ('Customer Success Engineer (India)', 'Remote', (30000, 45000, 'USD', 'year'), '2026-03-12'),
        ('Business & Sales Operations Domain Expert', 'Bay Area, CA (eligible: USA)', (60, 100, 'USD', 'hour'), '2026-08-19')],
    'greenhouse': [('3D Modeling & Python Specialist - Freelance AI Trainer Project', 'World Wide - Remote', (None, None, '', ''), '2026-05-04')],
    'meridial_marketplace': [('Pin to Product', 'Remote', (0.15, 0.15, 'USD', 'unit'), '2026-10-30')],
    'afterquery': [('Example role', 'Remote', (40, 60, 'USD', 'hour'), '2026-12-01'), ('Example pool', 'Remote', (None, None, '', ''), None)],
    'turing': [('Android Personal Account Rater', 'Remote (eligible: India, Pakistan, Egypt, Brazil, Colombia, Ghana)', (None, 15, 'USD', 'hour'), '2026-12-22')],
    'babel': [('Japanese Conversation Partner (AI Training) - 日本語グループ会話の収録（AI学習用)', 'Remote (eligible: Japan)', (12.25, 12.25, 'USD', 'audio-hour'), '2026-12-18')],
    'outlier': [('Bring Your Voice to AI Training - French CA (Québécois)', 'Remote (eligible: Canada, United States)', (None, 25, 'USD', 'hour'), '2026-11-16')],
    'rws': [('AI Conversation Recording Contributor - Assamese', 'Remote (eligible: India)', (4, 4, 'USD', 'hour'), '2026-10-21')],
    'welo': [('Artemis AI Data Rater - Swedish', 'Remote (eligible: Bulgaria)', (10, 10, 'USD', 'hour'), '2026-11-06')],
    'aurora': [
        ('General Application - GLOBAL', 'Remote', (None, None, '', ''), '2025-06-17'),
        ('Paid Online User Research Survey Bengali Native Speakers', 'Remote (eligible: India, Bangladesh)', (10, 10, 'USD', 'one-time'), '2026-12-03'),
        # "Georgia" beside Alabama and California is the US state
        ('Remote Audio Tasks – Polish Language', 'Remote (eligible: Poland, United States, Brazil, Germany)', (12, 12, 'USD', 'hour'), '2026-10-01')],
    'remo': [('AI Filmmaker', 'Remote', (30, 60, 'USD', 'hour'), '2026-10-22')],
    'innodata': [('AI Content - Flexible Hours', 'Remote (eligible: United States, Canada)', (15, 15, 'USD', 'hour'), '2026-06-02')],
    'sme': [
        ('Workforce Experience Specialists', 'Hybrid (eligible: Bangladesh)', (35000, 50000, 'BDT', 'month'), None),
        ('Slovenian Language Expert', 'Remote (eligible: Austria, Croatia, Hungary, Italy, Slovenia, United States)', (None, 25, 'USD', 'hour'), None)],
    'oneforma': [('Paid App Referral Study for Smartphone Users in Japan', 'Remote (eligible: Japan)', (45, 45, 'USD', 'one-time'), '2026-12-14')],
    'sovrano': [('Civil Engineering Expert, AI Trainer', 'Remote (eligible: United States, Canada, United Kingdom, Australia, Ireland)', (40, 125, 'USD', 'hour'), '2026-12-19')],
    'vetto': [
        ('Game Development - Private Repos', 'Remote', (200, 200, 'USD', 'task'), '2026-12-22'),
        ('General Talent Pool — Experts in Other Fields', 'Remote', (10, 50, 'USD', 'hour'), '2026-10-16')],
    'telus': [('Voice Recording Project - United Kingdom', 'Remote (eligible: United Kingdom)', (100, 365, 'USD', 'hour'), '2026-11-11')],
}


class Lists(unittest.TestCase):
    maxDiff = None

    def test_every_list(self):
        for name, want in LISTS.items():
            with self.subTest(name):
                jobs = parsers.JSON_PARSERS[name](data(name), {'platform': name})
                got = [(j['title'], j['location'], pay(j), j['posted_at'] and j['posted_at'][:10]) for j in jobs]
                self.assertEqual(got, want)
                for j in jobs:
                    self.assertTrue(j['job_key'].startswith(name + ':') and j['url'].startswith('https://'), j)

    def test_every_platform_that_is_on_has_a_test(self):
        sites = json.loads((SAMPLES.parent.parent / 'sites.json').read_text(encoding='utf-8'))['sites']
        used = {s['parser'] for s in sites if s.get('enabled', True) and s.get('parser')}
        self.assertEqual(used - set(LISTS), set())


class Details(unittest.TestCase):
    def test_meridial_job_record(self):
        listed = parsers.parse_meridial_marketplace(data('meridial_marketplace'), {'platform': 'meridial'})[0]
        j = parsers.meridial_marketplace_detail(listed, data('meridial_detail'), {'platform': 'meridial'})
        self.assertEqual((j['location'], pay(j)), ('Remote (eligible: South Korea)', (20, 20, 'USD', 'hour')))
        self.assertIn('Korean Transcription Assessment [Pickle] (30 min)', j['description'])

    def test_telus_job_record(self):
        listed = parsers.parse_telus(data('telus'), {'platform': 'telus'})[0]
        j = parsers.telus_detail(listed, data('telus_detail'), {'platform': 'telus'})
        self.assertEqual(pay(j), (100, 365, 'USD', 'hour'))
        self.assertIn('TELUS Digital is seeking participants', j['description'])


class Micro1(unittest.TestCase):
    """micro1 stores several pay figures for one job. Its page shows the yearly one when there is one."""

    def setUp(self):
        self.jobs = {j['title']: j for j in parsers.parse_micro1_upload(data('micro1_upload'), {'platform': 'micro1'})}

    def test_yearly_pay_wins_over_the_internal_hourly_figure(self):
        self.assertEqual(pay(self.jobs['Software Engineer, Mobile App']), (220000, 350000, 'USD', 'year'))

    def test_yearly_pay_wins_over_monthly_too(self):
        self.assertEqual(pay(self.jobs['Strategic Project Lead, U.S. Government']), (350000, 500000, 'USD', 'year'))

    def test_hourly_and_monthly_stay_as_they_are(self):
        self.assertEqual(pay(self.jobs['Aircraft and Naval Platform SME']), (80, 250, 'USD', 'hour'))
        self.assertEqual(pay(self.jobs['Monthly example']), (8000, 12000, 'USD', 'month'))

    def test_closed_jobs_are_left_out(self):
        self.assertNotIn('Closed example', self.jobs)

    def test_a_passed_end_date_does_not_hide_an_open_job(self):
        """micro1 gives every job an end date 60 days after posting, and keeps listing it after that."""
        sites = json.loads((SAMPLES.parent.parent / 'sites.json').read_text(encoding='utf-8'))['sites']
        site = next(s for s in sites if s['name'] == 'micro1')
        item = data('micro1_upload')[0]
        item['posting']['validThrough'] = '2026-01-01'
        self.assertEqual(len(parsers.parse_micro1_upload([item], site)), 1)
        item['record']['job_status'] = 'closed'
        self.assertEqual(parsers.parse_micro1_upload([item], site), [])

    def test_the_portal_list_picks_pay_the_same_way(self):
        row = {'job_id': '1', 'job_name': 'A', **data('micro1_upload')[0]['record']}
        self.assertEqual(pay(parsers.parse_micro1({'data': [row]}, {'platform': 'micro1'})[0]), (220000, 350000, 'USD', 'year'))


class Pages(unittest.TestCase):
    def test_job_posting_page(self):
        j = parsers.parse_jobposting_page(page('jobposting'), 'https://terac.com/opportunities/x', {'platform': 'terac', 'keep_expired': True})
        self.assertEqual((j['title'], j['location'], pay(j)),
                         ('Data Analytics Experts: Benchmark Evaluation Project', 'Remote (eligible: Worldwide)', (100, 100, 'USD', 'hour')))

    def test_dataannotation(self):
        j = parsers.parse_dataannotation_page(page('dataannotation'), 'https://www.dataannotation.tech/job-board/3d', {'platform': 'dataannotation'})
        self.assertEqual((j['title'], j['location'], pay(j)), ('3D Graphics Engineer', 'Remote', (None, 100, 'USD', 'hour')))
        self.assertTrue(j['description'].startswith('Overview:'))

    def test_handshake(self):
        j = parsers.parse_handshake_page(page('handshake'), 'https://joinhandshake.com/ai/opportunities/x', {'platform': 'handshake'})
        self.assertEqual((j['source_id'], j['title'], j['employment_type'], pay(j)),
                         ('10178795', 'Engineering Expert', 'Part-time', (None, 55, 'USD', 'hour')))
        self.assertNotIn('Apply', j['description'])

    def test_begun(self):
        j = begun.to_job(data('begun')[0], {'platform': 'begun'})
        self.assertEqual((j['title'], pay(j)), ('Market Research & Consumer Insights Manager', (70, 70, 'USD', 'hour')))

    def test_mindrift(self):
        cards = mindrift.read_cards(page('mindrift'))
        self.assertEqual([(c['code'], mindrift.card_pay(c['pay'])) for c in cards],
                         [('F2A8515134', {'pay_max': 110.0, 'pay_currency': 'USD', 'pay_unit': 'hour'})])
        self.assertEqual(mindrift.place(data('mindrift_detail')), 'Santa Clara, United States')

    def test_mindrift_card_labelled_apply(self):
        cards = mindrift.read_cards(page('mindrift_apply'))
        self.assertEqual([(c['code'], mindrift.card_pay(c['pay'])) for c in cards],
                         [('803C3EC2D7', {'pay_max': 100.0, 'pay_currency': 'USD', 'pay_unit': 'hour'})])

    def test_mindrift_closed_cards_are_left_out(self):
        # Old layout: "Closed" beside "Apply". New layout: a closed card has no "Apply" button.
        closed = page('mindrift').replace('Open', 'Closed') + page('mindrift_apply').replace('Apply', '')
        self.assertEqual(mindrift.read_cards(closed), [])

    def test_rustlabs(self):
        self.assertEqual([c['slug'] for c in rustlabs.read_cards(page('rustlabs_home'))], ['worksite-video'])
        self.assertEqual(rustlabs.read_field('software', page('rustlabs_field'))['title'], 'Software engineering work for AI training')

    def test_appen(self):
        self.assertEqual(appen.js_list(page('appen'), 'BLOCK'), ['KE', 'VE', 'MM', 'TZ', 'NG'])
        self.assertEqual(appen.read_expert('accounting-experts', page('appen'))['pay'], {'pay_max': 160.0, 'pay_currency': 'USD', 'pay_unit': 'hour'})

    def test_appen_pages(self):
        """New expert pages are found by layout; unfinished, repeated and refer-a-friend pages are left out."""
        def expert(slug, title, text):
            return {'slug': slug, 'link': '', 'date_gmt': '2026-12-01T00:00:00', 'title': {'rendered': title}, 'content': {'rendered': text}}
        pages = data('appen_pages') + [
            expert('new-field', 'New Field', page('appen')),
            expert('engineers-india', 'Engineers (India)', page('appen').replace('<span>Remote', '<span>Based in India</span><span>Remote'))]
        stat = {'listed': 0, 'errors': 0}
        jobs = appen.read_pages(pages, ['KE'], ['new-field', 'gone'], {'platform': 'appen'}, stat)
        self.assertEqual([(j['source_id'], j['title'], j['location'], pay(j)) for j in jobs], [
            ('project-wasabi-en-ph-dec', 'Video Annotation Specialist - English (Project Wasabi Dec)', 'Remote (eligible: Philippines)', (2.2, 2.2, 'USD', 'hour')),
            ('project-norwegian-language-study-en-us', 'Norwegian Language Study (in person)', 'On-site (eligible: United States)', (200, 200, 'USD', 'one-time')),
            ('project-butterwort-ms-my', 'Speech Quality Rater - Malay (Project Butterwort)', 'Remote (eligible: Malaysia)', (None, 9, 'USD', 'hour')),
            ('expert-new-field', 'New Field', 'Remote', (None, 160, 'USD', 'hour')),
            ('expert-engineers-india', 'Engineers (India)', 'Remote (eligible: India)', (None, 160, 'USD', 'hour'))])
        self.assertIn('except Kenya', jobs[3]['description'])
        self.assertNotIn('except Kenya', jobs[4]['description'])
        self.assertEqual(stat['errors'], 1)  # 'gone' is on Appen's own list but has no page

    def test_appen_pay(self):
        def read(line):
            p = appen.project_pay(line)
            return p.get('pay_text') or (p['pay_min'], p['pay_max'], p['pay_unit'])
        self.assertEqual(read('Earn $8.70 to $10 per hour, remotely'), (8.7, 10, 'hour'))
        self.assertEqual(read('Earn US$87.55/hour (approx A$120) remotely'), (87.55, 87.55, 'hour'))
        self.assertEqual(read('Verdiene ortsunabhängig bis zu 24,89 USD (ca. 22 €) pro Arbeitsstunde'), (None, 24.89, 'hour'))
        self.assertEqual(read('远程工作，每工作 1 小时最高可赚 6.97 美元（约 ¥45）'), (None, 6.97, 'hour'))
        self.assertEqual(read('Kiếm ngay 15 USD (khoảng NT$470) khi hoàn thành dự án'), (15, 15, 'one-time'))
        self.assertEqual(read('Earn up to $840 in 4 weeks, remotely'), 'Earn up to $840 in 4 weeks, remotely')

    def test_transperfect_projects(self):
        cards = transperfect.read_list(page('transperfect_list'))
        self.assertEqual([(c['path'].split('/')[-1], c['Type'], c['Country'], c['City']) for c in cards], [
            ('racewalk-japan', 'Remote', 'Japan', ''),
            ('viola-voice-collection-tamil-hyderabad', 'On Site', 'India', 'Hyderabad')])
        j = transperfect.read_project(cards[1], page('transperfect_study'), {'platform': 'transperfect'})
        self.assertEqual((j['source_id'], j['location'], pay(j)),
                         ('project-viola-voice-collection-tamil-hyderabad', 'On-site (eligible: India)', (55, 55, 'USD', 'one-time')))
        self.assertTrue(j['description'].startswith('In person in Hyderabad.'))
        self.assertNotRegex(j['description'], r'(?i)referral|refer someone|registration link')
        self.assertIsNone(transperfect.read_project(cards[1], page('transperfect_empty'), {'platform': 'transperfect'}))

    def test_transperfect_pay(self):
        def read(words):
            soup = BeautifulSoup(f'<article><h4>Compensation:</h4><p>{words}</p><h4>Next</h4><p>$9</p></article>', 'html.parser')
            p = transperfect.read_pay(soup)
            return p.get('pay_text') or (p.get('pay_min'), p.get('pay_max'), p.get('pay_unit'))
        self.assertEqual(read('Expected compensation up to the hourly rate of $14 on average. Wire is only for payments that exceed $50.'), (None, 14, 'hour'))
        self.assertEqual(read('You will receive the following compensation for your participation: Adults: $160 Children: $190'), 'Adults: $160 Children: $190')
        self.assertEqual(read('To be announced.'), (None, None, None))

    def test_transperfect_board_keeps_only_freelance_ai_work(self):
        jobs = transperfect.read_offers(data('transperfect_board'), {'platform': 'transperfect'})
        self.assertEqual([(j['title'].split(' (')[0], j['location'], j['employment_type']) for j in jobs],
                         [('Registered Nurse', 'Remote (eligible: United States)', 'Contract')])

    def test_workada(self):
        def read(name):
            return parsers.parse_workada_page(page(name), 'https://workada.com/opportunities/x', {'platform': 'workada'})
        field, task = read('workada_field'), read('workada_task')
        self.assertEqual((field['title'], field['location'], pay(field)),
                         ('Life Sciences Research Advisor (Neuroscience)', 'Remote (eligible: US)', (100, 100, 'USD', 'hour')))
        self.assertEqual(pay(task), (325, 325, 'USD', 'task'))
        self.assertIn('Docker', task['description'])
        self.assertNotIn('First name', task['description'])

    def test_abaka_leaves_out_office_jobs(self):
        rows = {'jobs': [{'id': n, 'title': n, 'employmentType': n} for n in ('FullTime', 'Intern', 'Contract')]}
        self.assertEqual([j['title'] for j in parsers.parse_ashby(rows, {'platform': 'abaka', 'skip_staff': True})], ['Contract'])
        self.assertEqual(len(parsers.parse_ashby(rows, {'platform': 'x'})), 3)

    def test_aligned(self):
        jobs = aligned.read_roles(page('aligned'), {'platform': 'aligned'})
        self.assertEqual([(j['title'], j['location'], pay(j), j['posted_at'][:10]) for j in jobs],
                         [('Senior Electrical Engineering Consultant', 'Remote', (100, 130, 'USD', 'hour'), '2026-01-14')])
        self.assertTrue(jobs[0]['url'].endswith('/opportunities/senior-electrical-engineering-consultant'))
        self.assertTrue(jobs[0]['description'].endswith('Learn more: our experts page'))

    def test_rise(self):
        nursing, chinese, french = rise.read_jobs(page('rise'), {'platform': 'rise'})  # the full-time sales job is left out
        self.assertEqual((nursing['location'], pay(nursing)), ('Remote', (None, None, '', '')))
        self.assertIn('/jobs/healthcare%2Fnursing-ai-training-specialist-%E2%80%94-', nursing['url'])
        self.assertEqual((chinese['location'], pay(chinese), chinese['posted_at'][:10]),
                         ('Remote (eligible: East Asia, Southeast Asia)', (15, 45, 'USD', 'hour'), '2025-09-10'))
        self.assertTrue(french['location'].startswith('Remote (eligible: France, Canada, Belgium, Switzerland, Luxembourg, Monaco, Algeria,'))

    def test_vetto_details(self):
        job = parsers.parse_vetto(data('vetto'), {'platform': 'vetto'})[1]
        full = parsers.vetto_detail(job, data('vetto_detail'), {})
        self.assertEqual((full['job_key'], pay(full)), (job['job_key'], pay(job)))
        self.assertNotEqual(full['content_hash'], job['content_hash'])
        for words in ("Don't see a pool", 'Who can apply', 'Phase 2 — Project Selection', 'paid per approved task'):
            self.assertIn(words, full['description'])
        self.assertNotRegex(full['description'], r'##|\*\*')

    def test_alignerr(self):
        job = json.loads(alignerr.NEXT_DATA.search(page('alignerr')).group(1))['props']['pageProps']['job']
        self.assertEqual((job['name'], alignerr._num(job['lowerBoundHourlyRate'])), ('DevOps / IaC Engineer', 90))


    def test_atlas(self):
        j = atlas.read_offer(page('atlas_offer'), page('atlas_home'), {'platform': 'atlas'})
        self.assertEqual((j['title'], j['location'], j['pay_text']), ('Record at home, get paid', 'Remote', 'Per approved hour'))
        self.assertIn('iPhone 11 or newer', j['description'])
        self.assertIn('withdraw $10 or more', j['description'])
        self.assertNotIn('invite', j['description'])


class Braintrust(unittest.TestCase):
    def test_only_ai_work_is_kept(self):
        cards = braintrust.read_cards(page('braintrust_list'))
        self.assertEqual([(c['id'], braintrust.is_ai_work(c)) for c in cards], [('19309', False), ('19326', True), ('18189', True)])
        self.assertTrue(braintrust.is_ai_work({'client': 'New client', 'title': 'Welsh AI Trainer'}))
        self.assertFalse(braintrust.is_ai_work({'client': 'Bank', 'title': 'Applied AI Researcher'}))

    def test_job_page(self):
        j = braintrust.read_job('19304', page('braintrust_job'), {'platform': 'braintrust'})
        self.assertEqual((j['title'], j['employment_type'], pay(j)),
                         ('COBOL & Java Migration Expert – AI Training', 'Freelance', (75, 90, 'USD', 'hour')))
        self.assertEqual(j['location'], 'Remote (eligible: Europe, Finland, France, Germany, Norway, Poland, Portugal, Spain, Sweden, '
                                        'United Kingdom, United States)')
        self.assertTrue(j['description'].startswith('We are looking for an experienced software engineer'))
        self.assertIsNotNone(j['posted_at'])

    def test_a_job_that_names_only_cities_is_in_person(self):
        j = braintrust.read_job('18094', page('braintrust_in_person'), {'platform': 'braintrust'})
        self.assertEqual((j['location'], pay(j)), ('On-site (eligible: United States)', (1600, 1600, 'USD', 'one-time')))

    def test_pay(self):
        self.assertEqual(braintrust.read_pay('$1,350/task', 'Per task')['pay_unit'], 'task')
        self.assertEqual(braintrust.read_pay('$170k – $185k/yr', 'Annual'), {'pay_text': '$170k – $185k/yr'})  # never read as $170


class Imerit(unittest.TestCase):
    def read(self, name):
        return imerit.read_job('1', page(name), {'platform': 'imerit'})

    def test_two_countries_in_the_header(self):
        j = self.read('imerit_two')
        self.assertEqual((j['location'], j['employment_type'], j['posted_at'][:10]), ('Remote (eligible: Egypt, Israel)', 'Hourly contract', '2026-10-31'))

    def test_a_long_country_list_is_read_in_full(self):
        j = self.read('imerit_many')
        self.assertNotIn('Eligible countries', j['location'])
        self.assertEqual(len(j['location'].split(', ')), 59)
        self.assertTrue(j['location'].startswith('Remote (eligible: United Arab Emirates, Albania, Argentina, Austria'), j['location'])
        self.assertEqual(j['employment_type'], 'Hourly contract')
        self.assertTrue(j['description'].startswith('AI Content Reviewer'), j['description'][:80])

    def test_a_single_date_is_not_a_country(self):
        j = self.read('imerit_one_date')
        self.assertEqual((j['location'], j['posted_at'][:10]), ('Remote (eligible: United States)', '2026-12-06'))


if __name__ == '__main__':
    unittest.main()
