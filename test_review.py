import copy
import tempfile
import unittest
from pathlib import Path
import review
from matching import plan, new_record
site = dict(name='West Field', street='120 Northwest Lane', city='Hudson', state='OH', zip='44236', phone='330-555-0100', care_offerings=['Memory Support'], source_url='https://example.org/west')
parent = dict(name='Bellhaven Senior Living (Parent Account)', account_id='B')

def facility(aid='F', owner='X', rev=500, ar=10):
    return dict(new_record(site, owner), account_id=aid, lifetime_revenue=rev, outstanding_ar=ar, chow_current_account='', duplicate_of_account='')

class Fake:

    def __init__(self, rows):
        self.rows = copy.deepcopy(rows)
        self.writes = []

    def accounts(self):
        return copy.deepcopy(self.rows)

    def patch(self, aid, data):
        self.writes.append((aid, data))
        next((r for r in self.rows if r['account_id'] == aid)).update(data)

    def create(self, data):
        self.writes.append(('create', data))
        self.rows.append(dict(data, account_id='NEW' + str(len(self.rows)), lifetime_revenue=0, outstanding_ar=0, duplicate_of_account='', chow_current_account=''))

class Tests(unittest.TestCase):

    def setUp(self):
        old = review.folder
        self.addCleanup(setattr, review, 'folder', old)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        review.folder = Path(tmp.name)
        self.c = review.db()
        self.addCleanup(self.c.close)
        self.api = Fake([parent, facility()])
        self.pid = review.save(self.c, [site], self.api.accounts())[0]['id']

    def choose(self, action):
        return review.decide(self.c, self.api, self.pid, action)

    def test_reject(self):
        self.choose('reject')
        review.save(self.c, [site], self.api.accounts())
        self.assertFalse(review.queue(self.c)[0])
        self.assertFalse(self.api.writes)

    def test_chow(self):
        self.choose('approve')
        self.assertEqual(self.api.rows[1], dict(facility(), chow_current_account='NEW2'))
        self.assertEqual(self.api.rows[2]['parent_id'], 'B')
        self.assertFalse(review.queue(self.c)[0])
        with self.assertRaises(RuntimeError):
            self.choose('approve')
        self.assertEqual(len(self.api.writes), 2)

    def test_direct(self):
        for rev, ar in [(0, 5), (30, 0), (0, 0)]:
            self.assertEqual(plan([parent, facility(rev=rev, ar=ar)], [site])[0]['changes'], dict(parent_id='B'))

    def test_stale(self):
        self.api.rows[1]['outstanding_ar'] = 0
        with self.assertRaises(RuntimeError):
            self.choose('approve')
        self.assertFalse(self.api.writes)

    def test_lost_response(self):
        create = self.api.create

        def interrupted(values):
            create(values)
            raise TimeoutError()
        self.api.create = interrupted
        with self.assertRaises(TimeoutError):
            self.choose('approve')
        self.choose('recover')
        self.assertEqual(len(self.api.rows), 3)
        self.assertEqual(self.api.rows[1]['chow_current_account'], 'NEW2')

    def test_duplicate(self):
        a, b = (facility('a', 'B', 0, 0), facility('b', 'B', 0, 0))
        b.update(phone='', billing_street='120 NW Ln')
        result = plan([parent, a, b], [site])
        self.assertEqual(result[0]['changes'], dict(status='Inactive', duplicate_of_account='a'))

    def test_different_state(self):
        self.assertEqual(plan([parent, dict(facility(), billing_state='CO')], [site])[0]['kind'], 'Create')

    def test_web(self):
        client = review.app.test_client()
        self.assertEqual(client.get('/').status_code, 200)
        self.assertEqual(client.post('/', data=dict(action='approve', id=self.pid)).status_code, 403)

    def test_missing_balances(self):
        result = plan([parent, facility(rev=None)], [site])
        self.assertEqual(result[0]['kind'], 'Ambiguous')
        self.assertNotIn('parent_id', result[0]['changes'])
