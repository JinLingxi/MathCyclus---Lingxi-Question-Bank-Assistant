import unittest

from scripts.audit_bank_consistency import conclusion_letters, duplicate_groups, inspect_record, selected_letters


class BankConsistencyTests(unittest.TestCase):
    def test_choice_letters_and_roman_statements(self):
        self.assertEqual(selected_letters("$A、C$。"), "AC")
        self.assertEqual(conclusion_letters("故选 II、III。", 5), "")
        self.assertEqual(conclusion_letters("所以选 A、D。", 4), "AD")

    def test_duplicate_bytes_exclude_hard_links(self):
        physical = {1: ("hash", 100, 1, 1, 2), 2: ("hash", 100, 1, 1, 1)}
        files = [(1, ["one", "hash"]), (1, ["link", "hash"])]
        self.assertEqual(list(duplicate_groups(files, physical)), [])
        rows = list(duplicate_groups(files + [(2, ["copy", "hash"])], physical))
        self.assertEqual(rows[0][:4], ["hash", 2, 100, 100])

    def test_missing_structured_options_with_blanks_is_a_type_review(self):
        q = dict(question_id="Q", question_type_id=2, stem_tex=r"填写\underline{ }",
                 choices_json="[]", answer_tex="甲乙", solution_tex="解析")
        findings, _ = inspect_record(q, [], {"paper_links": [True]})
        self.assertEqual([label for label, _ in findings], ["题型"])

    def test_solution_mismatch(self):
        q = dict(question_id="Q", question_type_id=1, stem_tex="选择",
                 choices_json='["x","y"]', answer_tex="B", solution_tex="因此故选 A。")
        findings, _ = inspect_record(q, [], {"book_links": [True]})
        self.assertIn(("解析", "结尾选项与登记答案不同"), findings)
