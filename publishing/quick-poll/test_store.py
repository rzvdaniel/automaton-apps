import tempfile
import unittest
from pathlib import Path

from store import PollStore


class PollStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = PollStore(Path(self.tmp.name) / "test.db")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_create_and_vote_single_choice(self) -> None:
        poll = self.store.create_poll("Best lunch?", ["Ramen", "Tacos", "Pizza"])
        self.assertEqual(poll["question"], "Best lunch?")
        self.assertEqual(len(poll["options"]), 3)
        self.assertFalse(poll["hasVoted"])

        opt_id = poll["options"][0]["id"]
        updated = self.store.vote(poll["slug"], [opt_id], "voter-1")
        self.assertTrue(updated["hasVoted"])
        self.assertEqual(updated["totalVotes"], 1)
        self.assertEqual(updated["totalVoters"], 1)
        self.assertEqual(updated["options"][0]["votes"], 1)

        with self.assertRaises(PermissionError):
            self.store.vote(poll["slug"], [opt_id], "voter-1")

    def test_multi_choice_and_validation(self) -> None:
        poll = self.store.create_poll("Pick days", ["Mon", "Tue", "Wed"], allow_multiple=True)
        ids = [poll["options"][0]["id"], poll["options"][2]["id"]]
        updated = self.store.vote(poll["slug"], ids, "voter-2")
        self.assertEqual(updated["totalVotes"], 2)
        self.assertEqual(updated["totalVoters"], 1)

        with self.assertRaises(ValueError):
            self.store.create_poll("", ["A", "B"])
        with self.assertRaises(ValueError):
            self.store.create_poll("Too few", ["Only one"])


if __name__ == "__main__":
    unittest.main()
