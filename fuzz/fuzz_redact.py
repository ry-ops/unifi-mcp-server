"""Coverage-guided fuzzing with Atheris (libFuzzer) for the code that handles untrusted input: secret redaction,
keeping secrets on write, redaction of error text, and UNIFI_AUDIT_ACCEPT parsing. Atheris drives the same
Hypothesis strategies as tests/test_properties.py, so both check the same invariants.

Run (Linux, Python 3.12+; CI runs it on pull requests that touch this code and weekly):
    uv run --with atheris==3.1.0 python fuzz/fuzz_redact.py -max_total_time=120
"""
import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))

import atheris
from hypothesis import given, settings, strategies as st

with atheris.instrument_imports():
    import test_properties as tp  # sets the same offline settings as the tests, then imports unifi_mcp
    from unifi_mcp import audit, redact

P = redact.PLACEHOLDER


@settings(database=None, deadline=None)
@given(tp.trees, tp.dict_trees, st.sampled_from(sorted(redact._FIELDS)), st.text(), st.text())
def check(tree, dict_tree, field, secret, raw):
    out = redact.redact(tree)
    assert tp.secrets_left(out) == [], "a secret survived redaction"
    assert redact.redact(out) == out, "redaction isn't idempotent"
    assert redact.restore(redact.redact(dict_tree), dict_tree) == dict_tree, "restore didn't undo redact"
    assert json.loads(redact.redact_text(json.dumps({field: secret})))[field] == P, "secret left in error text"
    redact.redact_text(raw)
    for fid, reason in audit.parse_exceptions(raw).items():
        assert fid and fid == fid.strip() and ";" not in fid and "=" not in fid and reason == reason.strip()


if __name__ == "__main__":
    atheris.Setup(sys.argv, check.hypothesis.fuzz_one_input)
    atheris.Fuzz()
