import pytest


@pytest.fixture(autouse=True)
def no_real_bookings_lookup(monkeypatch, request):
    """Prompt building reads guest bookings and memory; unit tests must never hit real Firestore."""
    if request.module.__name__ not in ("test_stay", "test_memory"):
        monkeypatch.setattr("concierge.context.stay.context", lambda *a, **k: "")
        monkeypatch.setattr("concierge.context.memory.context", lambda *a, **k: "")
