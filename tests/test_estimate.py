from fathom.research.estimate import parse_estimate_json


def test_parse_valid_json():
    est = parse_estimate_json(
        '{"p": 0.55, "rationale": "because", "counterargument": "unless", "confidence": 0.4}'
    )
    assert est is not None
    assert est.p == 0.55


def test_parse_markdown_fence():
    text = """```json
{"p": 0.7, "rationale": "a", "counterargument": "b", "confidence": 0.5}
```"""
    est = parse_estimate_json(text)
    assert est is not None
    assert est.p == 0.7


def test_reject_invalid():
    bad = '{"p": 2, "rationale": "", "counterargument": "x", "confidence": 1}'
    assert parse_estimate_json(bad) is None
    assert parse_estimate_json("not json") is None
