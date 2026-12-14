import unittest

from scripts.audit_formal_ledger import duplicate_class, signature


class LedgerTests(unittest.TestCase):
    def test_figure_identity_and_choice_order(self):
        def key(alias, digest, options):
            asset = dict(asset_id="A", role="problem", file_path=alias + ".png", file_hash=digest)
            return signature([r"\questionasset{" + alias + "}", *options], [asset])

        first, guard = key("fig", "abc", ["1", "2"])
        self.assertFalse(guard)
        self.assertEqual(first, key("renamed", "abc", ["1", "2"])[0])
        self.assertNotEqual(first, key("fig", "xyz", ["1", "2"])[0])
        self.assertNotEqual(first, key("fig", "abc", ["2", "1"])[0])
        self.assertTrue(signature([r"\questionasset{unknown}"], [])[1])

    def test_distinguish_answer_and_context(self):
        item = dict(type=1, answer="C", solution="解法", guard=set(), assets=())
        self.assertEqual(duplicate_class([item, item]), "正文解答一致")
        self.assertEqual(duplicate_class([item, dict(item, answer="$C$")]), "仅选项答案格式不同")
        self.assertEqual(duplicate_class([item, dict(item, answer="A")]), "同文选项答案冲突")
        self.assertEqual(duplicate_class([item, dict(item, guard={"短题干"})]), "核图或上下文")
        self.assertEqual(duplicate_class([item, dict(item, solution="另一解")]), "同文解析不同")
        self.assertEqual(duplicate_class([item, dict(item, type=3)]), "同文题型不同")
