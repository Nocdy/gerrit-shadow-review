import unittest
import sqlite3
from shadow_review.context_walk import walk

class TestContextWalk(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(':memory:')
        self.conn.execute("CREATE TABLE nodes(id INTEGER PRIMARY KEY, path TEXT, uncertain INTEGER)")
        self.conn.execute("CREATE TABLE defs(name TEXT, node INTEGER)")
        self.conn.execute("CREATE TABLE refs(name TEXT, node INTEGER)")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def seed(self, nodes, defs, refs):
        for n in nodes: self.conn.execute("INSERT INTO nodes VALUES (?, ?, ?)", n)
        for d in defs: self.conn.execute("INSERT INTO defs VALUES (?, ?)", d)
        for r in refs: self.conn.execute("INSERT INTO refs VALUES (?, ?)", r)
        self.conn.commit()

    def test_detail_view_sanitizes_context_summary(self):
        from shadow_review import console
        job = {'result': {'context_summary': {'nodes': 5, 'groups': 1, 'bytes': 642, 'gates': ['xml_change', 'unsafe-raw'], 'anchors': [{'text': 'unsafe-body'}]}}}
        detail = console._detail_view(job, True)
        self.assertNotIn('result', detail)
        detail = console._detail_view(job, False)
        cs = detail['result']['context_summary']
        self.assertEqual(cs['nodes'], 5)
        self.assertEqual(cs['groups'], 1)
        self.assertEqual(cs['bytes'], 642)
        self.assertEqual(cs['gates'], ['xml_change'])
        self.assertNotIn('anchors', cs)
        self.assertNotIn('unsafe-raw', cs['gates'])

    def test_ambiguous(self):
        # Two definitions matching one reference
        self.seed([(1, 'p1', 0), (2, 'p2', 0)], [('x', 1), ('x', 2)], [('x', 1)])
        _, reasons = walk(self.conn, [1], 5, 100)
        self.assertIn('ambiguous', reasons)

    def test_unresolved(self):
        # Reference to absent definition
        self.seed([(1, 'p', 0)], [], [('missing', 1)])
        _, reasons = walk(self.conn, [1], 5, 100)
        self.assertIn('unresolved', reasons)

    def test_leaf_normal(self):
        # Leaf without any refs is normal
        self.seed([(1, 'p', 0)], [('x', 1)], [])
        visits, reasons = walk(self.conn, [1], 5, 100)
        self.assertEqual(len(reasons), 0)
        self.assertTrue(len(visits) > 0)

    def test_mutual_recursion(self):
        # Two mutually recursive calls
        self.seed([(1, 'a', 0), (2, 'b', 0)], [('y', 1), ('z', 2)], [('z', 1), ('y', 2)])
        visits, _ = walk(self.conn, [1], 5, 100)
        ids = {v[0] for v in visits}
        self.assertEqual(len(ids), 2)

    def test_uncertain(self):
        # uncertain=1 reports 'dynamic'
        self.seed([(1, 'p', 1)], [('x', 1)], [])
        _, reasons = walk(self.conn, [1], 5, 100)
        self.assertIn('dynamic', reasons)

    def test_truncated(self):
        # Node with 33 distinct missing refs triggers 'truncated'
        self.seed([(1, 'p', 0)], [], [(f'm{i}', 1) for i in range(33)])
        _, reasons = walk(self.conn, [1], 5, 100)
        self.assertIn('truncated', reasons)

if __name__ == '__main__':
    unittest.main()
