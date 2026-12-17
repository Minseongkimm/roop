import unittest

from src.text import tokenize, top_words


class TestTopWords(unittest.TestCase):
    def test_tokenize_is_unchanged(self) -> None:
        self.assertEqual(tokenize("It's A test, 2 times!"), ["it's", "a", "test", "times"])

    def test_counts_order_and_ties(self) -> None:
        text = "The cat and the hat. THE end! cat?"
        self.assertEqual(top_words(text, 3), [("the", 3), ("cat", 2), ("and", 1)])

    def test_stopwords_are_case_insensitive(self) -> None:
        text = "The cat and the hat. THE end! cat?"
        self.assertEqual(top_words(text, 2, {"THE", "And"}), [("cat", 2), ("end", 1)])
        self.assertEqual(top_words(text, 2, frozenset({"the"})), [("cat", 2), ("and", 1)])

    def test_apostrophes_are_stripped_at_the_edges(self) -> None:
        self.assertEqual(top_words("'hello' hello it's '' ' it's", 5), [("hello", 2), ("it's", 2)])

    def test_n_limits(self) -> None:
        self.assertEqual(top_words("a b", 0), [])
        self.assertEqual(top_words("a b", -3), [])
        self.assertEqual(top_words("b a a", 10), [("a", 2), ("b", 1)])
        self.assertEqual(top_words("", 3), [])


if __name__ == "__main__":
    unittest.main()
