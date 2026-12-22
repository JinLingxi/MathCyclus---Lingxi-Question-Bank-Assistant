import tempfile
import unittest
from pathlib import Path

from components.paper_history import _apply, _drop, _paginate, _questions, markdown, sheets, visible_pages
from services.paper_arrangement import change, parse


class PaperHistoryTests(unittest.TestCase):
    def test_reflow_matches_saved_tex_after_edit(self):
        tex = "\n".join(
            r"\begin{problem}" + str(i) + r"\end{problem}\begin{answer}答案\end{answer}"
            for i in range(17)
        )
        paper = parse(tex)
        layout = change(paper.layout(), "move", 1, 12)
        layout = change(layout, "heading", 6, (None, 0, "第二章"))
        bodies = [body for _, body in _questions(tex)]
        quick = _paginate((layout["headings"].get(i, []), bodies[q]) for i,q in enumerate(layout["order"]))
        saved = sheets(paper.render(layout))
        self.assertEqual([[q[2] for q in pg] for pg in quick], [[q[2] for q in pg] for pg in saved])

    def test_multi_pages(self):
        self.assertEqual(visible_pages(14, 5, 6), (1, 2, 3, 4, 5, 6))
        self.assertEqual(visible_pages(14, 7, 6), (7, 8, 9, 10, 11, 12))
        self.assertEqual(visible_pages(14, 14, 6), (13, 14))
        self.assertEqual(visible_pages(7, 7, 6), (7,))

    def test_custom_group_size(self):
        self.assertEqual(visible_pages(12, 5, 5), (1, 2, 3, 4, 5))
        self.assertEqual(visible_pages(12, 6, 5), (6, 7, 8, 9, 10))
        self.assertEqual(visible_pages(12, 12, 5), (11, 12))
        self.assertEqual(visible_pages(3, 2, 20), (1, 2, 3))
        with self.assertRaises(ValueError):
            visible_pages(3, 2, 0)

    def test_drag_across_pages_and_undo(self):
        layout = {"order": list(range(10)), "headings": {4: [{"title": "向量", "level": 0}]}}
        state = {"layout": layout, "undo": [], "redo": [], "revision": 0}
        event = {"token": "a", "from": 0, "to": 8}
        self.assertFalse(_drop(state, event, "a", 0, 7))
        self.assertTrue(_drop(state, event, "a", 0, 9))
        self.assertEqual(state["layout"]["order"], [1,2,3,4,5,6,7,8,0,9])
        self.assertEqual(state["layout"]["headings"], layout["headings"])
        self.assertFalse(_drop(state, event, "b", 0, 9))
        _apply(state, "undo")
        self.assertEqual(state["layout"], layout)
        _apply(state, "redo")
        self.assertEqual(state["layout"]["order"][8], 0)

    def test_visible_pages(self):
        self.assertEqual(visible_pages(0, 1, 2), ())
        self.assertEqual(visible_pages(1, 1, 2), (1,))
        self.assertEqual(visible_pages(10, 2, 2), (1, 2))
        self.assertEqual(visible_pages(10, 3, 2), (3, 4))
        self.assertEqual(visible_pages(10, 10, 2), (9, 10))
        self.assertEqual(visible_pages(9, 10, 2), (9,))
        self.assertEqual(visible_pages(10, 6, 1), (6,))

    def test_headings_comments_and_order(self):
        body = r"""
        \begin{document}
        % \begin{problem}hidden\end{problem}
        \chapter{第一章}\section{集合}
        \begin{question}问一\end{question}
        \begin{lanbox}折扣 $5\%$\end{lanbox}
        \end{document}
        \begin{question}隐藏\end{question}
        """
        questions = [q for page in sheets(body) for q in page]
        self.assertEqual([q[0] for q in questions], [1, 2])
        self.assertEqual(questions[0][1], ["第一章", "集合"])
        self.assertIn(r"5\%", questions[1][2])

    def test_pagination_never_drops_a_question(self):
        blocks = [r"\begin{problem}" + "题" * i + r"\end{problem}" for i in (1, 3, 2600, 50, 300, 700)]
        pages = sheets("".join(blocks))
        self.assertGreater(len(pages), 1)
        self.assertEqual([q[2] for page in pages for q in page], blocks)
        self.assertEqual(sheets(""), [])

    def test_choice_image_and_path_boundary(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "paper"
            root.mkdir()
            (root / "a.png").write_bytes(b"figure")
            (root.parent / "x.png").write_bytes(b"private")
            text = markdown(
                r"\begin{choices}\choice{{\adjustbox{max totalsize={\linewidth}{.70\textheight},keepaspectratio}{\includegraphics{a.png}}}}"
                r"\choice{{\includegraphics{../x.png}}}\end{choices}", root
            )
            self.assertEqual(text.count("data:image/png;base64,"), 1)
            self.assertIn("配图请查看", text)
            self.assertNotIn("adjustbox", text)
            self.assertEqual(text.count("<!--mc-choice-item-->"), 2)

