from fathom.jobs.scan import record_triage_usage


class _Budget:
    def __init__(self):
        self.calls = []

    def record(self, cost, calls=1):
        self.calls.append((cost, calls))


def test_skipped_triage_is_not_counted_as_a_model_call():
    budget = _Budget()
    record_triage_usage(budget, cost=0.0, skipped=True)
    assert budget.calls == []


def test_real_triage_is_counted():
    budget = _Budget()
    record_triage_usage(budget, cost=0.01, skipped=False)
    assert budget.calls == [(0.01, 1)]
