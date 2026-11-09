import test_meta_lead as meta_lead


class Cursor:
    def __init__(self, existing_rows=()):
        self.existing_rows = list(existing_rows)
        self.insert_values = None
        self.rowcount = 0
        self.result = None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, values=None):
        if "SELECT lead_id, phone, canonical_phone" in query:
            return
        if "INSERT INTO public.leads" in query:
            self.insert_values = values
            self.rowcount = 1
            self.result = (42,)

    def fetchall(self):
        return self.existing_rows

    def fetchone(self):
        return self.result


class Connection:
    def __init__(self, cursor):
        self.cursor_instance = cursor

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return self.cursor_instance

    def commit(self):
        pass

    def rollback(self):
        pass


def lead_data(phone):
    return {
        "leadgen_id": "SYNTHETIC-LEADGEN",
        "name": "Synthetic Lead",
        "email": "synthetic@example.invalid",
        "phone": phone,
        "enquiry": None,
        "campaign_id": None,
        "location": None,
    }


def test_meta_leadgen_stores_valid_phone_as_canonical(monkeypatch):
    cursor = Cursor()
    monkeypatch.setattr(
        meta_lead.psycopg,
        "connect",
        lambda **_kwargs: Connection(cursor),
    )
    monkeypatch.setattr(meta_lead, "assign_lead_and_notify", lambda *_args: None)

    inserted = meta_lead.save_crm_lead_with_password(
        lead_data("+1 415 555 2671"),
        "synthetic-only",
    )

    assert inserted is True
    assert cursor.insert_values["phone"] == "+14155552671"
    assert cursor.insert_values["canonical_phone"] == "+14155552671"


def test_meta_leadgen_does_not_create_duplicate_phone_identity(monkeypatch):
    cursor = Cursor([
        (42, "+14155552671", "+14155552671"),
    ])
    monkeypatch.setattr(
        meta_lead.psycopg,
        "connect",
        lambda **_kwargs: Connection(cursor),
    )
    monkeypatch.setattr(meta_lead, "assign_lead_and_notify", lambda *_args: None)

    inserted = meta_lead.save_crm_lead_with_password(
        lead_data("+1 415 555 2671"),
        "synthetic-only",
    )

    assert inserted is False
    assert cursor.insert_values is None


def test_meta_leadgen_keeps_lead_without_invalid_phone(monkeypatch):
    cursor = Cursor()
    monkeypatch.setattr(
        meta_lead.psycopg,
        "connect",
        lambda **_kwargs: Connection(cursor),
    )
    monkeypatch.setattr(meta_lead, "assign_lead_and_notify", lambda *_args: None)

    inserted = meta_lead.save_crm_lead_with_password(
        lead_data("4155552671"),
        "synthetic-only",
    )

    assert inserted is True
    assert cursor.insert_values["phone"] is None
    assert cursor.insert_values["canonical_phone"] is None
