from pathlib import Path
import tempfile
import unittest
from services.paper_arrangement import parse,change,save_copy

SOURCE=r"""\documentclass{ctexart}
\begin{document}
\section{集合}
% === Begin Label Data ===
% ID: Q000001
% === End  Label Data ===

\begin{problem}第一题\end{problem}
\begin{answer}A\end{answer}
\begin{solutions}甲\end{solutions}

\subsection{子集}
% === Begin Label Data ===
% ID: Q000002
% === End  Label Data ===
\begin{problem}第二题\end{problem}
\begin{answer}B\end{answer}
\begin{solutions}乙\end{solutions}
\end{document}"""


class ArrangementTests(unittest.TestCase):
    def test_move_and_titles(self):
        paper=parse(SOURCE)
        layout=paper.layout()
        self.assertEqual(paper.render(layout),SOURCE)
        moved=change(layout,"move",0,1)
        self.assertEqual(moved["headings"],layout["headings"])
        text=paper.render(moved)
        self.assertLess(text.index("Q000002"),text.index("第二题"))
        self.assertLess(text.index("乙"),text.index("子集"))
        self.assertLess(text.index("子集"),text.index("Q000001"))
        self.assertEqual(parse(text).pieces,paper.pieces[::-1])
        self.assertEqual(paper.render(layout),SOURCE)
        with self.assertRaises(ValueError):
            change(layout,"move",0,-1)

    def test_edit_and_remove(self):
        paper=parse(SOURCE)
        layout=change(paper.layout(),"heading",1,(None,0,"第一章"))
        self.assertIn(r"\section{第一章}",paper.render(layout))
        renamed=change(layout,"heading",1,(1,1,"新节"))
        self.assertIn(r"\subsection{新节}",paper.render(renamed))
        removed=change(renamed,"remove",1,1)
        self.assertNotIn(r"\subsection",paper.render(removed))
        with self.assertRaises(ValueError):
            change(layout,"heading",0,(None,0," "))

    def test_copy_preserves_assets_and_original(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)/"original"
            folder.mkdir()
            path=folder/"original.tex"
            path.write_text(SOURCE,encoding='utf8')
            (folder/"a.png").write_bytes(b"image")
            new=save_copy(path,"新版",SOURCE+r"\includegraphics{a.png}")
            self.assertEqual((new.parent/"a.png").read_bytes(),b"image")
            self.assertEqual(path.read_text(encoding="utf8"),SOURCE)
            for bad in ["../outside","新版","original"]:
                with self.assertRaises(ValueError):
                    save_copy(path,bad,SOURCE)
            with self.assertRaises(ValueError):
                save_copy(path,"编译失败",SOURCE,lambda path:{"ok":False})
            self.assertFalse((folder.parent/"编译失败").exists())

