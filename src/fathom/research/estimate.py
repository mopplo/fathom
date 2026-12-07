from __future__ import annotations

import json
import re

from pydantic import ValidationError

from fathom.core.models import ForecastEstimate

_JSON_RE = re.compile(r"\{.*\}", re.DOTALL)


def parse_estimate_json(text: str) -> ForecastEstimate | None:
    raw = text.strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.startswith("json"):
            raw = raw[4:].strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        match = _JSON_RE.search(text)
        if not match:
            return None
        try:
            data = json.loads(match.group(0))
        except json.JSONDecodeError:
            return None
    try:
        return ForecastEstimate.model_validate(data)
    except ValidationError:
        return None
