"""Property-based (fuzz) tests with Hypothesis for the code that handles what the API and the AI send:
secret redaction, keeping secrets on write, and parsing UNIFI_AUDIT_ACCEPT.

Run with: uv run python -m unittest discover -s tests
"""
import json, os, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# The same settings as test_tools.py: unittest imports this module first, and the client reads them once on import.
os.environ["UNIFI_API_KEY"] = "test-key"
os.environ["UNIFI_CONSOLE_ID"] = "CONSOLE:1"
os.environ["UNIFI_SITE_ID"] = "11111111-1111-1111-1111-111111111111"
os.environ["UNIFI_READ_ONLY"] = "false"

from hypothesis import given, settings, strategies as st

import unifi_mcp.audit as audit_mod
import unifi_mcp.redact as redact

P = redact.PLACEHOLDER
SECRET_KEYS = sorted(redact._FIELDS) + ["preSharedKey", "secret", "privateKey"]

text = st.text(max_size=20).filter(lambda s: s != P)
keys = st.one_of(st.sampled_from(SECRET_KEYS), st.text(min_size=1, max_size=12))
scalars = st.one_of(st.none(), st.booleans(), st.integers(), text)
# JSON-like trees, the shape of every API response
trees = st.recursive(scalars, lambda kids: st.one_of(st.lists(kids, max_size=4),
                                                     st.dictionaries(keys, kids, max_size=5)), max_leaves=25)
# The same without lists: restore() matches list items by content, so it may (rightly) refuse ambiguous lists
dict_trees = st.recursive(scalars, lambda kids: st.dictionaries(keys, kids, max_size=5), max_leaves=25)


def secrets_left(value):
    """Secret-keyed strings in value that aren't the placeholder."""
    if isinstance(value, dict):
        return [v for k, v in value.items() if redact.is_secret(k) and isinstance(v, str) and v and v != P] + \
               [s for v in value.values() for s in secrets_left(v)]
    if isinstance(value, list):
        return [s for v in value for s in secrets_left(v)]
    return []


class RedactProperties(unittest.TestCase):
    @settings(max_examples=300, deadline=None)
    @given(trees)
    def test_no_secret_survives(self, value):
        self.assertEqual(secrets_left(redact.redact(value)), [])

    @settings(max_examples=300, deadline=None)
    @given(trees)
    def test_idempotent(self, value):
        once = redact.redact(value)
        self.assertEqual(redact.redact(once), once)

    @settings(max_examples=300, deadline=None)
    @given(trees)
    def test_placeholder_only_where_a_secret_was(self, value):
        self.assertEqual(redact.has_placeholder(redact.redact(value)), bool(secrets_left(value)) or redact.has_placeholder(value))

    @settings(max_examples=300, deadline=None)
    @given(dict_trees)
    def test_restore_undoes_redact(self, value):
        """An AI that reads an object and writes it back unchanged sends the real secrets, not the placeholder."""
        self.assertEqual(redact.restore(redact.redact(value), value), value)

    @settings(max_examples=300, deadline=None)
    @given(st.sampled_from(sorted(redact._FIELDS)), st.text(), st.dictionaries(st.text(max_size=8), text, max_size=3))
    def test_redact_text_hides_secret_in_json(self, field, secret, other):
        body = dict(other, **{field: secret})
        out = redact.redact_text(json.dumps(body))
        self.assertEqual(json.loads(out)[field], P)

    @settings(max_examples=300, deadline=None)
    @given(st.text())
    def test_redact_text_never_raises(self, s):
        self.assertIsInstance(redact.redact_text(s), str)


class AuditExceptionsProperties(unittest.TestCase):
    @settings(max_examples=300, deadline=None)
    @given(st.text())
    def test_parse_never_raises_and_ids_are_clean(self, raw):
        out = audit_mod.parse_exceptions(raw)
        for fid, reason in out.items():
            self.assertTrue(fid)
            self.assertEqual(fid, fid.strip())
            self.assertNotIn(";", fid)
            self.assertNotIn("=", fid)
            self.assertEqual(reason, reason.strip())

    @settings(max_examples=200, deadline=None)
    @given(st.dictionaries(st.text(alphabet=st.characters(blacklist_characters=";="), min_size=1).map(str.strip).filter(bool),
                           st.text(alphabet=st.characters(blacklist_characters=";")).map(str.strip), max_size=5))
    def test_round_trip(self, entries):
        raw = ";".join(f"{k} = {v}" if v else k for k, v in entries.items())
        self.assertEqual(audit_mod.parse_exceptions(raw), entries)


if __name__ == "__main__":
    unittest.main()
