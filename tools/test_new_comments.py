import importlib.util
import pathlib
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("new_comments", pathlib.Path(__file__).with_name("new-comments.py"))
nc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nc)

DIFF = "+++ b/app/x.py\n" + "".join(f"+# note {i}\n" for i in range(4)) + "+x = 1\n"


def run(diff, body=""):
    with tempfile.TemporaryDirectory() as d:
        path = pathlib.Path(d, "d.diff")
        path.write_text(diff)
        bodyfile = pathlib.Path(d, "b.md")
        bodyfile.write_text(body)
        return nc.main([str(path), "--body-file", str(bodyfile)])


class NewComments(unittest.TestCase):
    def test_four_comments_fail(self):
        self.assertEqual(run(DIFF), 1)

    def test_comments_line_passes(self):
        self.assertEqual(run(DIFF, "Summary\nComments: workaround for #12\n"), 0)

    def test_three_pass(self):
        self.assertEqual(run("+++ b/a.py\n+# a\n+# b\n+# c\n"), 0)

    def test_other_languages_and_docstrings(self):
        self.assertEqual(run("+++ b/a.ts\n+// a\n+/* b\n+ * c\n+ */\n"), 1)
        self.assertEqual(run('+++ b/a.py\n+    """one\n+    two\n+    three\n+    four"""\n'), 1)

    def test_code_and_shebang_ignored(self):
        self.assertEqual(run("+++ b/a.sh\n+#!/bin/sh\n+echo '# no'\n+url = 'http://x'\n"), 0)


if __name__ == "__main__":
    unittest.main()
