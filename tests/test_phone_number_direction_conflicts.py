"""
A phone number must never end up inbound (or outbound) for two agents at
once - call routing can only ever answer with one of them. Before this fix,
get_number_by_phone's most-recent-wins ordering was the only thing standing
between that and silently stale duplicate rows (found live 2026-11-27). These
tests cover the actual fix: create_phone_number/update_phone_number in
twilio_repo.py and plivo_repo.py now demote any other active row that would
otherwise overlap on direction to 'none', and report what they demoted.
"""
import uuid

import pytest


class _FakeQuery:
    """Minimal stand-in for the supabase-py chained query builder that
    actually filters/mutates an in-memory table, so these tests exercise the
    real conflict-resolution logic rather than a scripted return value."""

    def __init__(self, rows: list[dict]):
        self._rows = rows
        self._filters: list[tuple] = []
        self._op = None
        self._payload = None

    def select(self, *_a, **_kw):
        self._op = "select"
        return self

    def insert(self, payload):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload):
        self._op = "update"
        self._payload = payload
        return self

    def delete(self):
        self._op = "delete"
        return self

    def eq(self, field, value):
        self._filters.append(("eq", field, value))
        return self

    def neq(self, field, value):
        self._filters.append(("neq", field, value))
        return self

    def in_(self, field, values):
        self._filters.append(("in", field, set(values)))
        return self

    def order(self, *_a, **_kw):
        return self

    def limit(self, *_a, **_kw):
        return self

    def _matches(self, row: dict) -> bool:
        for kind, field, value in self._filters:
            if kind == "eq" and row.get(field) != value:
                return False
            if kind == "neq" and row.get(field) == value:
                return False
            if kind == "in" and row.get(field) not in value:
                return False
        return True

    def execute(self):
        if self._op == "insert":
            row = dict(self._payload)
            row.setdefault("id", str(uuid.uuid4()))
            row.setdefault("direction", "both")
            row.setdefault("is_active", True)  # DB column default, not set explicitly on insert
            self._rows.append(row)
            return _Result([dict(row)])
        matched = [r for r in self._rows if self._matches(r)]
        if self._op == "update":
            for r in matched:
                r.update(self._payload)
        elif self._op == "delete":
            for r in matched:
                self._rows.remove(r)
        # Copies, not the stored objects themselves - the real supabase-py
        # client always hands back a fresh dict parsed from its HTTP
        # response, never a reference callers could taint for later reads.
        return _Result([dict(r) for r in matched])


class _Result:
    def __init__(self, data):
        self.data = data


class _FakeDb:
    def __init__(self):
        self.rows: dict[str, list[dict]] = {"twilio_phone_numbers": [], "plivo_phone_numbers": []}

    def table(self, name):
        return _FakeQuery(self.rows[name])


USER = "user-1"


@pytest.fixture
def fake_db(mocker):
    db = _FakeDb()
    mocker.patch("app.telephony.twilio.twilio_repo.get_supabase", return_value=db)
    mocker.patch("app.telephony.plivo.plivo_repo.get_supabase", return_value=db)
    return db


class TestTwilioDirectionConflicts:
    def test_second_inbound_number_demotes_the_first_to_none(self, fake_db):
        from app.telephony.twilio import twilio_repo as repo

        first = repo.create_phone_number(USER, "+15550001111")
        repo.update_phone_number(first["id"], USER, direction="inbound")

        second = repo.create_phone_number(USER, "+15550001111")
        result = repo.update_phone_number(second["id"], USER, direction="inbound")

        refreshed_first = repo.get_phone_number(first["id"], USER)
        assert refreshed_first["direction"] == "none"
        assert result["direction"] == "inbound"
        assert result["_direction_conflicts"][0]["id"] == first["id"]

    def test_inbound_and_outbound_on_the_same_number_do_not_conflict(self, fake_db):
        from app.telephony.twilio import twilio_repo as repo

        inbound_row = repo.create_phone_number(USER, "+15550002222")
        repo.update_phone_number(inbound_row["id"], USER, direction="inbound")

        outbound_row = repo.create_phone_number(USER, "+15550002222")
        result = repo.update_phone_number(outbound_row["id"], USER, direction="outbound")

        assert "_direction_conflicts" not in result
        assert repo.get_phone_number(inbound_row["id"], USER)["direction"] == "inbound"
        assert repo.get_phone_number(outbound_row["id"], USER)["direction"] == "outbound"

    def test_creating_a_second_row_alone_does_not_touch_the_first(self, fake_db):
        """create_phone_number's new row starts at the DB's own direction='both'
        default (migration 0030), but that's not a real assignment yet -
        PhoneNumberCreate has no direction field, so nothing should be
        resolved (or demoted) until the admin explicitly sets a direction
        via update_phone_number."""
        from app.telephony.twilio import twilio_repo as repo

        first = repo.create_phone_number(USER, "+15550003333")
        repo.update_phone_number(first["id"], USER, direction="inbound")

        second = repo.create_phone_number(USER, "+15550003333")

        assert "_direction_conflicts" not in second
        assert repo.get_phone_number(first["id"], USER)["direction"] == "inbound"

    def test_different_numbers_never_conflict(self, fake_db):
        from app.telephony.twilio import twilio_repo as repo

        a = repo.create_phone_number(USER, "+15550004444")
        repo.update_phone_number(a["id"], USER, direction="inbound")
        b = repo.create_phone_number(USER, "+15550005555")
        result = repo.update_phone_number(b["id"], USER, direction="inbound")

        assert "_direction_conflicts" not in result
        assert repo.get_phone_number(a["id"], USER)["direction"] == "inbound"


class TestPlivoDirectionConflicts:
    def test_second_inbound_number_demotes_the_first_to_none(self, fake_db):
        from app.telephony.plivo import plivo_repo as repo

        first = repo.create_phone_number(USER, "+15556660000")
        repo.update_phone_number(first["id"], USER, direction="inbound")

        second = repo.create_phone_number(USER, "+15556660000")
        result = repo.update_phone_number(second["id"], USER, direction="inbound")

        assert repo.get_phone_number(first["id"], USER)["direction"] == "none"
        assert result["_direction_conflicts"][0]["id"] == first["id"]

    def test_matches_bare_and_plus_prefixed_forms(self, fake_db):
        """Plivo's webhook posts numbers without the leading '+' - the same
        candidate-matching get_number_by_phone already relies on must also
        catch a conflict regardless of which form each row was stored with."""
        from app.telephony.plivo import plivo_repo as repo

        first = repo.create_phone_number(USER, "+15557770000")
        repo.update_phone_number(first["id"], USER, direction="inbound")

        second = repo.create_phone_number(USER, "15557770000")  # no leading '+'
        result = repo.update_phone_number(second["id"], USER, direction="inbound")

        assert repo.get_phone_number(first["id"], USER)["direction"] == "none"
        assert result["_direction_conflicts"][0]["id"] == first["id"]
