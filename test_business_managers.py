from datetime import datetime

from fastapi.testclient import TestClient

import backend.auth as auth
import backend.business_managers as business_managers
import backend.main as main


ADMIN = {"user_id": 10, "user_type_id": 1, "status": 1}


class Result:
    def __init__(
        self,
        rows=None,
        row=None,
        rowcount=None,
        inserted_id=31,
        scalar=None,
    ):
        self.rows = rows or []
        self.row = row
        self.rowcount = rowcount
        self.inserted_primary_key = (inserted_id,)
        self.scalar = scalar

    def mappings(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.row

    def one(self):
        return self.row

    def scalar_one(self):
        if self.scalar is not None:
            return self.scalar
        return self.row if self.row is not None else len(self.rows)


class ListConnection:
    def __init__(self, rows):
        self.rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        if statement.is_select:
            sql = str(statement)
            compiled = statement.compile().params
            statuses = next(
                (value for key, value in compiled.items()
                 if key.startswith("status")),
                (1, 2),
            )
            rows = [row for row in self.rows if row["status"] in statuses]
            if "count(" in sql.lower():
                return Result(scalar=len(rows))
            return Result(rows=rows)
        return Result()


class ListEngine:
    def __init__(self, rows):
        self.connection = ListConnection(rows)

    def connect(self):
        return self.connection


class WriteConnection:
    def __init__(self, existing=None, target=None, duplicate=None):
        self.existing = existing
        self.target = target
        self.duplicate = duplicate
        self.assignment_active = True
        self.insert_statement = None
        self.update_statement = None
        self.select_count = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        if statement.is_insert:
            self.insert_statement = statement
            return Result(inserted_id=31)
        if statement.is_update:
            self.update_statement = statement
            self.assignment_active = False
            return Result(rowcount=1)
        self.select_count += 1
        if self.select_count == 1 and self.target is not None:
            return Result(row=self.target)
        if self.select_count == 1 and self.existing is not None:
            return Result(row=self.existing)
        if self.select_count == 2:
            return Result(row=self.duplicate or self.existing)
        return Result(row=self.target)


class WriteEngine:
    def __init__(self, **kwargs):
        self.connection = WriteConnection(**kwargs)

    def begin(self):
        return self.connection

    def connect(self):
        return self.connection


class AssignmentConnection:
    def __init__(self, manager_exists=True, sales_person_exists=True,
                 duplicate=False, assigned_elsewhere=False):
        self.manager_exists = manager_exists
        self.sales_person_exists = sales_person_exists
        self.duplicate = duplicate
        self.assigned_elsewhere = assigned_elsewhere
        self.assignment_active = True
        self.insert_statement = None
        self.update_statement = None
        self.assignment_checks = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, statement):
        if statement.is_insert:
            self.insert_statement = statement
            return Result(inserted_id=81)
        if statement.is_update:
            self.update_statement = statement
            self.assignment_active = False
            return Result(rowcount=1)
        sql = str(statement)
        if "NOT (EXISTS" in sql:
            return Result(rows=[] if self.assigned_elsewhere else ([{
                "user_id": 22,
                "first_name": "Aisha",
                "last_name": "Agent",
                "email": "aisha@example.com",
                "phone": None,
            }] if not self.assignment_active else []))
        if "business_manager_assignments" in sql:
            if "SELECT business_manager_assignments.id" in sql:
                self.assignment_checks += 1
                if self.assignment_checks > 1:
                    return Result(
                        row=(81,) if self.assigned_elsewhere else None
                    )
                return Result(row=(81,) if self.duplicate else None)
            return Result(rows=[{
                "user_id": 22,
                "first_name": "Aisha",
                "last_name": "Agent",
                "email": "aisha@example.com",
                "phone": None,
            }] if self.assignment_active else [])
        compiled = statement.compile().params
        role_id = compiled.get("user_type_id_1")
        if "ORDER BY" in sql:
            return Result(rows=[{
                "user_id": 22,
                "first_name": "Aisha",
                "last_name": "Agent",
                "email": "aisha@example.com",
                "phone": None,
            }])
        if role_id == 2:
            return Result(row=(20,) if self.manager_exists else None)
        if role_id == 3:
            return Result(row=(22,) if self.sales_person_exists else None)
        return Result(rows=[{
            "user_id": 22,
            "first_name": "Aisha",
            "last_name": "Agent",
            "email": "aisha@example.com",
            "phone": None,
        }])


class AssignmentEngine:
    def __init__(self, **kwargs):
        self.connection = AssignmentConnection(**kwargs)

    def connect(self):
        return self.connection

    def begin(self):
        return self.connection


def manager_row(user_id=31, status=1):
    return {
        "user_id": user_id,
        "first_name": "Morgan",
        "last_name": "Manager",
        "email": "morgan@example.com",
        "phone": "+15550000001",
        "password": "hashed-password",
        "user_type_id": 2,
        "status": status,
        "created_at": datetime(2026, 9, 1, 10, 0),
        "updated_at": datetime(2026, 9, 1, 10, 0),
        "created_by": 10,
        "updated_by": 10,
    }


def payload(**overrides):
    values = {
        "first_name": "Morgan",
        "last_name": "Manager",
        "email": "morgan@example.com",
        "phone": "+15550000001",
        "password": "Strong-password-123",
        "confirm_password": "Strong-password-123",
    }
    values.update(overrides)
    return values


def setup_function():
    main.app.dependency_overrides.clear()
    main.app.dependency_overrides[business_managers.admin_user] = lambda: ADMIN


def teardown_function():
    main.app.dependency_overrides.clear()


def test_admin_can_list_business_managers_without_password(monkeypatch):
    monkeypatch.setattr(business_managers, "engine",
                        ListEngine([manager_row()]))

    response = TestClient(main.app).get("/admin/business-managers")

    assert response.status_code == 200
    assert response.json()["business_managers"][0]["user_id"] == 31
    assert "password" not in response.text


def test_admin_business_manager_search_status_and_archived_combine(monkeypatch):
    rows = [
        {
            "user_id": 31,
            "first_name": "Morgan",
            "last_name": "Manager",
            "email": "morgan.manager@example.com",
            "phone": "+1 (555) 000-0031",
            "status": 1,
        },
        {
            "user_id": 32,
            "first_name": "Taylor",
            "last_name": "Archived",
            "email": "taylor@example.com",
            "phone": "+44 20 7946 0032",
            "status": 0,
        },
    ]

    class RecordingListConnection(ListConnection):
        def __init__(self):
            super().__init__(rows)
            self.statements = []

        def execute(self, statement):
            self.statements.append(statement)
            if "count(" in str(statement).lower():
                return Result(scalar=1)
            return Result(rows=[rows[0]])

    engine = type("RecordingEngine", (), {})()
    engine.connection = RecordingListConnection()
    engine.connect = lambda: engine.connection
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).get(
        "/admin/business-managers",
        params={
            "search": "MORGAN",
            "status": "active",
            "include_archived": "true",
            "page": 1,
            "page_size": 50,
        },
    )

    assert response.status_code == 200
    assert [row["user_id"] for row in response.json()["business_managers"]] == [31]
    assert response.json()["total_count"] == 1
    sql = " ".join(
        str(statement) for statement in engine.connection.statements
    )
    assert "users.first_name" in sql
    assert "users.email" in sql
    assert "users.phone" in sql
    assert "concat_ws" in sql.lower()


def test_admin_can_create_business_manager_with_role_two_and_hashed_password(monkeypatch):
    engine = WriteEngine()
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers", json=payload()
    )

    assert response.status_code == 201
    values = engine.connection.insert_statement.compile().params
    assert values["user_type_id"] == 2
    assert values["password"] != payload()["password"]
    assert auth.password_hash.verify(payload()["password"], values["password"])
    assert "password" not in response.text


def test_business_manager_create_accepts_valid_email(monkeypatch):
    engine = WriteEngine()
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers",
        json=payload(email=" user.name@company.co.in "),
    )

    assert response.status_code == 201
    assert engine.connection.insert_statement.compile().params["email"] == (
        "user.name@company.co.in"
    )


def test_business_manager_create_rejects_invalid_email(monkeypatch):
    engine = WriteEngine()
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers", json=payload(email="user@@gmail.com")
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Please enter a valid email address."
    assert engine.connection.insert_statement is None


def test_admin_can_create_business_manager_with_spaced_names(monkeypatch):
    engine = WriteEngine()
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers",
        json=payload(first_name="  John Mathew  ", last_name="  Team Lead  "),
    )

    assert response.status_code == 201
    values = engine.connection.insert_statement.compile().params
    assert values["first_name"] == "John Mathew"
    assert values["last_name"] == "Team Lead"


def test_create_rejects_numbers_in_first_name(monkeypatch):
    engine = WriteEngine()
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers", json=payload(first_name="John123")
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Please enter a valid first name using letters only."
    )
    assert engine.connection.insert_statement is None


def test_create_rejects_numbers_in_last_name(monkeypatch):
    engine = WriteEngine()
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers", json=payload(last_name="Fathima2")
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Please enter a valid last name using letters only."
    )
    assert engine.connection.insert_statement is None


def test_duplicate_email_is_rejected(monkeypatch):
    engine = WriteEngine(existing=(20,))
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers", json=payload()
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Email already exists"


def test_non_admin_cannot_access_business_manager_endpoints():
    main.app.dependency_overrides.pop(business_managers.admin_user)
    main.app.dependency_overrides[auth.current_user] = lambda: (
        {"user_id": 20, "user_type_id": 2, "status": 1})

    response = TestClient(main.app).get("/admin/business-managers")

    assert response.status_code == 403


def test_admin_can_update_business_manager(monkeypatch):
    engine = WriteEngine(target=manager_row())
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).patch(
        "/admin/business-managers/31",
        json={
            "first_name": "Updated",
            "last_name": "Manager",
            "email": "morgan@example.com",
            "phone": None,
            "status": 2,
        },
    )

    assert response.status_code == 200
    assert engine.connection.update_statement.compile().params["status"] == 2
    assert "password" not in response.text


def test_business_manager_update_accepts_valid_email(monkeypatch):
    engine = WriteEngine(target=manager_row())
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).patch(
        "/admin/business-managers/31",
        json={**payload(email="user@company.in"), "status": 1},
    )

    assert response.status_code == 200
    assert engine.connection.update_statement.compile().params["email"] == (
        "user@company.in"
    )


def test_business_manager_update_rejects_invalid_email(monkeypatch):
    engine = WriteEngine(target=manager_row())
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).patch(
        "/admin/business-managers/31",
        json={**payload(email="user name@gmail.com"), "status": 1},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "Please enter a valid email address."
    assert engine.connection.update_statement is None


def test_update_rejects_numbers_in_first_name(monkeypatch):
    engine = WriteEngine(target=manager_row())
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).patch(
        "/admin/business-managers/31",
        json={
            "first_name": "123John",
            "last_name": "Manager",
            "email": "morgan@example.com",
            "phone": None,
            "status": 1,
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Please enter a valid first name using letters only."
    )
    assert engine.connection.update_statement is None


def test_update_rejects_numbers_in_last_name(monkeypatch):
    engine = WriteEngine(target=manager_row())
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).patch(
        "/admin/business-managers/31",
        json={
            "first_name": "John",
            "last_name": "Manager01",
            "email": "morgan@example.com",
            "phone": None,
            "status": 1,
        },
    )

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Please enter a valid last name using letters only."
    )
    assert engine.connection.update_statement is None


def test_admin_can_activate_and_deactivate_business_manager(monkeypatch):
    engines = []

    def next_engine():
        engine = WriteEngine(target=manager_row())
        engines.append(engine)
        return engine

    engine = next_engine()
    monkeypatch.setattr(business_managers, "engine", engine)
    deactivate = TestClient(main.app).patch(
        "/admin/business-managers/31",
        json={**payload(), "status": 2},
    )
    engine = next_engine()
    monkeypatch.setattr(business_managers, "engine", engine)
    activate = TestClient(main.app).patch(
        "/admin/business-managers/31",
        json={**payload(), "status": 1},
    )

    assert deactivate.status_code == 200
    assert activate.status_code == 200


def test_admin_can_soft_delete_business_manager_without_physical_delete(
    monkeypatch,
):
    engine = WriteEngine(target=manager_row())
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).delete("/admin/business-managers/31")

    assert response.status_code == 200
    assert response.json() == {"deleted": True, "user_id": 31}
    assert engine.connection.update_statement is not None
    values = engine.connection.update_statement.compile().params
    assert values["status"] == 0
    assert values["updated_by"] == ADMIN["user_id"]
    assert engine.connection.insert_statement is None


def test_soft_deleted_business_manager_is_hidden_from_active_list(monkeypatch):
    rows = [manager_row(31, status=1), manager_row(32, status=0)]
    monkeypatch.setattr(business_managers, "engine", ListEngine(rows))

    active_response = TestClient(main.app).get("/admin/business-managers")
    archived_response = TestClient(main.app).get(
        "/admin/business-managers?include_archived=true")

    assert [item["user_id"]
            for item in active_response.json()["business_managers"]] == [31]
    assert {item["user_id"] for item in archived_response.json()[
        "business_managers"]} == {31, 32}


def test_non_admin_cannot_soft_delete_business_manager():
    main.app.dependency_overrides.pop(business_managers.admin_user)
    main.app.dependency_overrides[auth.current_user] = lambda: (
        {"user_id": 20, "user_type_id": 2, "status": 1})

    response = TestClient(main.app).delete("/admin/business-managers/31")

    assert response.status_code == 403


def test_admin_can_view_assigned_sales_persons(monkeypatch):
    engine = AssignmentEngine()
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).get(
        "/admin/business-managers/20/assignments")

    assert response.status_code == 200
    assert response.json()["assigned_sales_persons"][0]["user_id"] == 22


def test_admin_can_assign_active_sales_person_with_manual_type(monkeypatch):
    engine = AssignmentEngine()
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers/20/assignments",
        json={"sales_person_id": 22},
    )

    assert response.status_code == 201
    values = engine.connection.insert_statement.compile().params
    assert values["business_manager_id"] == 20
    assert values["sales_person_id"] == 22
    assert values["assigned_type_id"] == 1
    assert values["unassigned_at"] is None


def test_duplicate_active_assignment_is_rejected(monkeypatch):
    engine = AssignmentEngine(duplicate=True)
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers/20/assignments",
        json={"sales_person_id": 22},
    )

    assert response.status_code == 409
    assert engine.connection.insert_statement is None


def test_sales_person_cannot_be_assigned_to_another_manager(monkeypatch):
    engine = AssignmentEngine(assigned_elsewhere=True)
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).post(
        "/admin/business-managers/20/assignments",
        json={"sales_person_id": 22},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Sales Person is already assigned to another Business Manager."
    )
    assert engine.connection.insert_statement is None


def test_available_sales_persons_exclude_active_assignments_elsewhere(
    monkeypatch,
):
    engine = AssignmentEngine(assigned_elsewhere=True)
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).get(
        "/admin/business-managers/20/assignments")

    assert response.status_code == 200
    assert response.json()["available_sales_persons"] == []


def test_inactive_manager_or_sales_person_cannot_be_assigned(monkeypatch):
    manager_engine = AssignmentEngine(manager_exists=False)
    monkeypatch.setattr(business_managers, "engine", manager_engine)
    manager_response = TestClient(main.app).post(
        "/admin/business-managers/20/assignments",
        json={"sales_person_id": 22},
    )

    sales_engine = AssignmentEngine(sales_person_exists=False)
    monkeypatch.setattr(business_managers, "engine", sales_engine)
    sales_response = TestClient(main.app).post(
        "/admin/business-managers/20/assignments",
        json={"sales_person_id": 22},
    )

    assert manager_response.status_code == 409
    assert sales_response.status_code == 409


def test_admin_can_unassign_without_deleting_assignment(monkeypatch):
    engine = AssignmentEngine()
    monkeypatch.setattr(business_managers, "engine", engine)

    response = TestClient(main.app).delete(
        "/admin/business-managers/20/assignments/22")

    assert response.status_code == 200
    assert response.json()["unassigned"] is True
    assert engine.connection.update_statement is not None
    values = engine.connection.update_statement.compile().params
    assert values["unassigned_at"] is not None


def test_unassigned_sales_person_is_available_again(monkeypatch):
    engine = AssignmentEngine()
    monkeypatch.setattr(business_managers, "engine", engine)
    client = TestClient(main.app)

    unassign_response = client.delete(
        "/admin/business-managers/20/assignments/22")
    list_response = client.get("/admin/business-managers/20/assignments")

    assert unassign_response.status_code == 200
    assert list_response.status_code == 200
    assert [item["user_id"] for item in list_response.json()[
        "available_sales_persons"]] == [22]


def test_non_admin_cannot_assign_or_unassign():
    main.app.dependency_overrides.pop(business_managers.admin_user)
    main.app.dependency_overrides[auth.current_user] = lambda: (
        {"user_id": 20, "user_type_id": 2, "status": 1})

    client = TestClient(main.app)
    assign_response = client.post(
        "/admin/business-managers/20/assignments",
        json={"sales_person_id": 22},
    )
    unassign_response = client.delete(
        "/admin/business-managers/20/assignments/22")

    assert assign_response.status_code == 403
    assert unassign_response.status_code == 403
