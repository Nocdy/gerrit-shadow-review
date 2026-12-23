import json, os, sqlite3, tempfile, unittest
from shadow_review.ledger import Ledger

def _snap(**kw):
    s = dict(instance='one', project='p', change=42, patch_set=1,
             revision_sha='a'*40, base_sha='b'*40, parent_sha='b'*40,
             branch='develop', uploader_id=19, status='NEW', wip=False,
             lines=10, mergeable=True, submittable=True, independent=True,
             blocked=False, ai_vote=False, can_vote=True, can_submit=True,
             requirement_id='r1', build_branch='bb', changed_lines=10,
             complete=True)
    s.update(kw)
    return s

def _cfg(**kw):
    c = dict(project='p', gerrit_url='https://g', db=':memory:',
             model_url='https://m/chat/completions', model_name='m',
             mode='shadow', writeback=False, auto_merge=False,
             server_guard=True, allow_branches=['develop'],
             deny_branches=[], exempt_ids=[], reviewers=[],
             ci_dir='/tmp/ci', poll_seconds=60, max_files=100,
             max_lines=5000, risk_patterns=[], deadline_seconds=600,
             max_calls=10, max_tokens=4000, max_retries=3,
             verify_type='ci', config_id='one')
    c.update(kw)
    return c

class TL(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = self._tmpdir.name
        self.addCleanup(self._tmpdir.cleanup)
        self.db_path = os.path.join(self.tmp, 'l.db')
        self.db = Ledger(self.db_path)
        self.addCleanup(self.db.close)
        self.cfg = _cfg()
        self.snap = _snap()

    def _reload(self):
        return Ledger(self.db_path)

    def test_stable_id_version(self):
        j1 = self.db.observe(self.snap, 'STANDARD', self.cfg)
        j2 = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.assertEqual(j1['id'], j2['id'])
        self.assertEqual(j1['version'], j2['version'])

    def test_superseded_on_new_patchset(self):
        j1 = self.db.observe(self.snap, 'STANDARD', self.cfg)
        snap2 = _snap(patch_set=2, revision_sha='c'*40)
        self.db.observe(snap2, 'STANDARD', self.cfg)
        old = self.db.get(j1['id'])
        self.assertEqual(old['state'], 'SUPERSEDED')

    def test_old_job_save_rejected(self):
        j1 = self.db.observe(self.snap, 'STANDARD', self.cfg)
        snap2 = _snap(patch_set=2, revision_sha='c'*40)
        self.db.observe(snap2, 'STANDARD', self.cfg)
        j1['state'] = 'REVIEWING'
        with self.assertRaises(ValueError):
            self.db.save(j1)

    def test_late_patch_rejected(self):
        j1 = self.db.observe(self.snap, 'STANDARD', self.cfg)
        snap2 = _snap(patch_set=2, revision_sha='c'*40)
        self.db.observe(snap2, 'STANDARD', self.cfg)
        with self.assertRaises(ValueError):
            self.db.observe(self.snap, 'STANDARD', self.cfg)

    def test_wip_paused(self):
        snap = _snap(wip=True)
        j = self.db.observe(snap, 'STANDARD', self.cfg)
        self.assertEqual(j['state'], 'PAUSED')
        j2 = self.db.observe(snap, 'STANDARD', self.cfg)
        self.assertEqual(j['id'], j2['id'])

    def test_ready_restarts(self):
        snap_wip = _snap(wip=True)
        j = self.db.observe(snap_wip, 'STANDARD', self.cfg)
        self.assertEqual(j['state'], 'PAUSED')
        snap_ready = _snap(wip=False)
        j2 = self.db.observe(snap_ready, 'STANDARD', self.cfg)
        self.assertNotEqual(j2['state'], 'PAUSED')

    def test_abandoned_closed(self):
        snap = _snap(status='ABANDONED')
        j = self.db.observe(snap, 'STANDARD', self.cfg)
        self.assertEqual(j['state'], 'CLOSED')

    def test_save_and_restart(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        j['state'] = 'SHADOW_DONE'
        j['attempts'] = 3
        j['checks'] = {'ok': True}
        self.db.save(j)
        db2 = self._reload()
        j2 = db2.get(j['id'])
        self.assertEqual(j2['state'], 'SHADOW_DONE')
        self.assertEqual(j2['attempts'], 3)
        self.assertEqual(j2['checks'], {'ok': True})

    def test_cas_old_version(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        j_copy = dict(j)
        j_copy['state'] = 'REVIEWING'
        self.db.save(j_copy)
        j['state'] = 'HOLD'
        with self.assertRaises(ValueError):
            self.db.save(j)

    def test_cooldown_persist(self):
        until = 9999999999
        self.db.cooldown(until)
        db2 = self._reload()
        self.assertGreaterEqual(db2.cooldown(), until)

    def test_takeover(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.db.control(j['id'], 'takeover', j['version'], 'r1', 'admin', 'reason')
        self.assertTrue(self.db.taken(j['change']))
        self.assertFalse(self.db.current(j['id']))

    def test_takeover_exempt(self):
        j = self.db.observe(self.snap, 'EXEMPT', self.cfg)
        self.db.control(j['id'], 'takeover', j['version'], 'r1', 'admin', 'reason')
        self.assertTrue(self.db.taken(j['change']))
        self.assertFalse(self.db.current(j['id']))

    def test_dedup_request(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        r = self.db.control(j['id'], 'takeover', j['version'], 'r1', 'admin', 'reason')
        r2 = self.db.control(j['id'], 'takeover', j['version'], 'r1', 'admin', 'reason')
        self.assertEqual(r, r2)

    def test_conflict_request_id(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.db.control(j['id'], 'takeover', j['version'], 'r1', 'admin', 'reason')
        with self.assertRaises(ValueError):
            self.db.control(j['id'], 'release', j['version'], 'r1', 'admin', 'other')

    def test_release_new_generation(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.db.control(j['id'], 'takeover', j['version'], 'r1', 'admin', 'reason')
        self.db.control(j['id'], 'release', j['version']+1, 'r2', 'admin', 'reason')
        j2 = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.assertNotEqual(j2['id'], j['id'])

    def test_retry_no_release(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.db.control(j['id'], 'takeover', j['version'], 'r1', 'admin', 'reason')
        with self.assertRaises(ValueError):
            self.db.control(j['id'], 'retry', j['version']+1, 'r2', 'admin', 'reason')
        self.assertTrue(self.db.taken(j['change']))

    def test_human_lock(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        j['state'] = 'SHADOW_DONE'
        j['result'] = {'verdict': 'PASS', 'risk': 'LOW', 'findings': [],
                       'reasons': [], 'ci_ok': True, 'would_submit': False}
        self.db.save(j)
        j2 = self.db.get(j['id'])
        self.db.control(j2['id'], 'PASS', j2['version'], 'r1', 'admin', 'reason')
        j3 = self.db.get(j2['id'])
        self.assertEqual(j3['human'], 'PASS')
        j3['state'] = 'HOLD'
        with self.assertRaises(ValueError):
            self.db.save(j3)

    def test_configure_version_guard(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.db.configure({'writeback': False}, 1, 'admin')
        with self.assertRaises(ValueError):
            self.db.configure({'writeback': True}, 1, 'admin')

    def test_intent_unique(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.assertTrue(self.db.intent(j['id'], 'k1'))
        self.assertFalse(self.db.intent(j['id'], 'k1'))

    def test_intent_different_keys(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.assertTrue(self.db.intent(j['id'], 'k1'))
        self.assertTrue(self.db.intent(j['id'], 'k2'))

    def test_receipt_persist(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.db.intent(j['id'], 'k1')
        self.db.receipt(j['id'], 'k1', 'ACK')
        db2 = self._reload()
        self.assertEqual(db2.action_status(j['id'], 'k1'), 'ACK')

    def test_unknown_no_reexecute(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.db.intent(j['id'], 'k1')
        self.db.receipt(j['id'], 'k1', 'UNKNOWN')
        self.assertFalse(self.db.intent(j['id'], 'k1'))

    def test_policy_version(self):
        p = self.db.policy()
        self.assertEqual(p['policy_version'], 1)

    def test_events(self):
        j = self.db.observe(self.snap, 'STANDARD', self.cfg)
        self.db.control(j['id'], 'takeover', j['version'], 'r1', 'admin', 'reason')
        evts = self.db.events(j['id'])
        self.assertIsInstance(evts, list)
        self.assertGreater(len(evts), 0)

    def test_list_jobs(self):
        self.db.observe(self.snap, 'STANDARD', self.cfg)
        jobs = self.db.list_jobs()
        self.assertIsInstance(jobs, list)
        self.assertGreater(len(jobs), 0)

if __name__ == '__main__':
    unittest.main()
