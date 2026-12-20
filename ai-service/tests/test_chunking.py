import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from services.chunking_service import chunk_text  # noqa: E402
from services.pdf_service import clean_text  # noqa: E402

RAW = "First line\nwraps here.  \n \nSecond   para.\r\n\r\n\r\nThird.\fNext page."


class CleanTextTest(unittest.TestCase):
    def test_preserve_keeps_paragraphs_and_joins_wraps(self):
        self.assertEqual(clean_text(RAW, True),
                         "First line wraps here.\n\nSecond para.\n\nThird.\n\nNext page.")

    def test_old_behavior_collapses_everything(self):
        self.assertEqual(clean_text(RAW, False),
                         "First line wraps here. Second para. Third. Next page.")

    def test_empty(self):
        for flag in (True, False):
            self.assertEqual(clean_text(" \n\n\f ", flag), "")


class ChunkTextTest(unittest.TestCase):
    paras = ["alpha " * 10 + "end.", "beta " * 10 + "end.", "gamma " * 10 + "end."]

    def test_splits_on_paragraph_boundaries(self):
        self.assertEqual(chunk_text("\n\n".join(self.paras), 80, 0)[0], self.paras[0])

    def test_short_paragraphs_are_merged(self):
        self.assertEqual(chunk_text("a\n\nb\n\nc", 80, 0), ["a\n\nb\n\nc"])

    def test_size_limit_and_no_words_lost(self):
        text = "\n\n".join(" ".join(f"w{i}x{j}" for j in range(60)) for i in range(5))
        for size in (50, 200, 400):
            for overlap in (0, 30):
                chunks = chunk_text(text, size, overlap)
                # overlap and one joining space come on top of chunk_size
                self.assertLessEqual(max(map(len, chunks)), size + overlap + 1)
                self.assertLessEqual(set(text.split()), set(re.findall(r"\S+", " ".join(chunks))))

    def test_overlap_repeats_the_previous_tail(self):
        chunks = chunk_text("\n\n".join(self.paras), 80, 20)
        self.assertTrue(chunks[1].startswith(chunks[0][-20:]))

    def test_text_without_spaces_is_hard_split(self):
        self.assertEqual([len(c) for c in chunk_text("x" * 250, 100, 0)], [100, 100, 50])


if __name__ == "__main__":
    unittest.main()
