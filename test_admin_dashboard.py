import re
from backend import admin_dashboard


class FakeResults:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def first(self):
        return self._rows[0] if self._rows else None

    def all(self):
        return self._rows


class FakeConnection:
    def __init__(self, rows_by_query):
        self.rows_by_query = rows_by_query
        self.executed_queries = []
        self.executed_parameters = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, statement, parameters=None):
        query = str(statement).lower()
        self.executed_queries.append(query)
        self.executed_parameters.append(parameters or {})
        for key, rows in self.rows_by_query.items():
            marker = f"/* {key.lower()} */"
            if marker in query:
                return FakeResults(rows)
        raise KeyError(f"Unsupported dashboard query: {query[:120]}")


class FakeEngine:
    def __init__(self, rows_by_query):
        self.rows_by_query = rows_by_query
        self.connection = FakeConnection(rows_by_query)

    def connect(self):
        return self.connection


def test_get_dashboard_data_uses_existing_relationships_and_real_aggregates(monkeypatch):
    rows_by_query = {
        "summary": [{
            "total_leads": 220,
            "total_sales": 72,
            "total_revenue": 146500.0,
            "outstanding_amount": 24000.0,
            "paid_amount": 122500.0,
            "total_sales_persons": 12,
            "total_business_managers": 5,
            "total_products": 21,
        }],
        "sales_pipeline": [{
            "total_leads": 220,
            "draft_sales": 3,
            "confirmed_sales": 4,
            "completed_sales": 5,
            "cancelled_sales": 2,
        }],
        "hot_lead": [{
            "name": "Chris Green",
            "completed_sales_count": 4,
        }],
        "monthly_sales": [
            {"month_label": "Jan", "sales_count": 4, "revenue": 18500.0},
            {"month_label": "Feb", "sales_count": 6, "revenue": 22000.0},
        ],
        "leads_by_source": [
            {"source_name": "Meta Ads", "lead_count": 64},
            {"source_name": "Google Ads", "lead_count": 22},
        ],
        "lead_conversion": [{
            "total_leads": 220,
            "assigned_leads": 150,
            "converted_leads": 72,
            "conversion_rate": 32.73,
        }],
        "sales_by_product": [
            {"product_name": "Product A", "sales_count": 20, "revenue": 65000.0},
            {"product_name": "Product B", "sales_count": 12, "revenue": 32000.0},
        ],
        "payment_status": [
            {"payment_label": "Paid", "payment_count": 48},
            {"payment_label": "Pending", "payment_count": 18},
        ],
        "recent_sales": [{
            "sale_id": 801,
            "product_name": "Product A",
            "sales_person": "Alice Smith",
            "sale_amount": 2200.0,
            "payment_status": "Paid",
            "sale_status": "Confirmed",
            "created_at": "2026-09-28T00:00:00",
        }],
        "recent_leads": [{
            "lead_id": 501,
            "name": "Chris Green",
            "phone": "+123456789",
            "source_name": "Meta Ads",
            "sales_person": "Alice Smith",
            "lead_status": "New",
            "created_at": "2026-09-28T00:00:00",
        }],
    }
    test_engine = FakeEngine(rows_by_query)
    monkeypatch.setattr(admin_dashboard, "engine", test_engine)

    dashboard = admin_dashboard.get_dashboard_data(period="year", year=2026)

    assert dashboard["summary"]["total_leads"] == 220
    assert dashboard["summary"]["total_sales"] == 72
    assert dashboard["summary"]["total_revenue"] == 146500.0
    assert dashboard["summary"]["outstanding_amount"] == 24000.0
    assert dashboard["summary"]["paid_amount"] == 122500.0
    assert dashboard["summary"]["total_sales_persons"] == 12
    assert dashboard["summary"]["total_business_managers"] == 5
    assert dashboard["summary"]["total_products"] == 21
    assert dashboard["sales_pipeline"] == {
        "total_leads": 220,
        "draft_sales": 3,
        "confirmed_sales": 4,
        "completed_sales": 5,
        "cancelled_sales": 2,
    }
    assert dashboard["hot_lead"] == {
        "name": "Chris Green",
        "completed_sales_count": 4,
    }
    assert dashboard["sales_trend"][0]["month_label"] == "Jan"
    assert dashboard["leads_by_source"][0]["source_name"] == "Meta Ads"
    assert dashboard["lead_conversion"]["converted_leads"] == 72
    assert dashboard["sales_by_product"][0]["product_name"] == "Product A"
    assert dashboard["payment_status"][0]["payment_label"] == "Paid"
    assert dashboard["recent_sales"][0]["sale_id"] == 801
    assert dashboard["recent_leads"][0]["lead_id"] == 501
    hot_lead_query = next(
        query for query in test_engine.connection.executed_queries
        if "/* hot_lead */" in query
    )
    assert "join public.leads as l on l.lead_id = s.lead_id" in hot_lead_query
    assert "where s.sale_status = 3" in hot_lead_query
    assert "group by l.lead_id, l.name" in hot_lead_query
    assert "order by completed_sales_count desc, l.lead_id asc" in hot_lead_query
    pipeline_index = next(
        index for index, query in enumerate(test_engine.connection.executed_queries)
        if "/* sales_pipeline */" in query
    )
    pipeline_query = test_engine.connection.executed_queries[pipeline_index]
    assert "count(distinct l.lead_id)" in pipeline_query
    assert "join public.sale_status as status on status.id = s.sale_status" in pipeline_query
    assert "l.created_at >= :start_date" in pipeline_query
    assert "s.created_at >= :start_date" in pipeline_query
    parameters = test_engine.connection.executed_parameters[pipeline_index]
    assert parameters == {
        "start_date": admin_dashboard.datetime.fromisoformat(
            dashboard["period"]["start_date"]
        ),
        "end_date": admin_dashboard.datetime.fromisoformat(dashboard["period"]["end_date"]),
        "standardized_start_epoch": 1767205800.0,
        "standardized_end_epoch": 1798741800.0,
    }


def test_get_dashboard_data_returns_no_hot_lead_without_completed_sales(monkeypatch):
    rows_by_query = {
        "summary": [{}],
        "sales_pipeline": [{
            "total_leads": 0,
            "draft_sales": 0,
            "confirmed_sales": 0,
            "completed_sales": 0,
            "cancelled_sales": 0,
        }],
        "hot_lead": [],
        "monthly_sales": [],
        "leads_by_source": [],
        "lead_conversion": [{}],
        "sales_by_product": [],
        "payment_status": [],
        "recent_sales": [],
        "recent_leads": [],
    }
    monkeypatch.setattr(admin_dashboard, "engine", FakeEngine(rows_by_query))

    dashboard = admin_dashboard.get_dashboard_data(period="year", year=2026)

    assert dashboard["hot_lead"] == {
        "name": None,
        "completed_sales_count": 0,
    }


def test_normalize_hot_lead_contract_for_missing_blank_and_valid_rows():
    cases = (
        (None, {"name": None, "completed_sales_count": 0}),
        (
            {"name": None, "completed_sales_count": 3},
            {"name": None, "completed_sales_count": 0},
        ),
        (
            {"name": "  ", "completed_sales_count": 3},
            {"name": None, "completed_sales_count": 0},
        ),
        (
            {"name": " Chris Green ", "completed_sales_count": 4},
            {"name": "Chris Green", "completed_sales_count": 4},
        ),
    )

    for row, expected in cases:
        assert admin_dashboard._normalize_hot_lead(row) == expected


def test_month_period_bounds_cover_leap_and_regular_months():
    cases = [
        (2024, 2, admin_dashboard.datetime(2024, 3, 1), 29),
        (2023, 2, admin_dashboard.datetime(2023, 3, 1), 28),
        (2024, 12, admin_dashboard.datetime(2025, 1, 1), 31),
    ]

    for year, month, expected_end, expected_days in cases:
        start, end = admin_dashboard._period_bounds("month", month, year)

        assert start == admin_dashboard.datetime(year, month, 1)
        assert end == expected_end
        assert (end - start).days == expected_days


def test_month_analytics_share_selected_date_bounds(monkeypatch):
    rows_by_query = {
        "summary": [{}],
        "sales_pipeline": [{
            "total_leads": 0,
            "draft_sales": 0,
            "confirmed_sales": 0,
            "completed_sales": 0,
            "cancelled_sales": 0,
        }],
        "hot_lead": [],
        "monthly_sales": [{"month_label": "29", "sales_count": 0, "revenue": 0}],
        "leads_by_source": [],
        "lead_conversion": [{}],
        "sales_by_product": [],
        "payment_status": [],
        "recent_sales": [],
        "recent_leads": [],
    }
    test_engine = FakeEngine(rows_by_query)
    monkeypatch.setattr(admin_dashboard, "engine", test_engine)

    dashboard = admin_dashboard.get_dashboard_data(period="month", month=2, year=2024)

    expected_parameters = {
        "start_date": admin_dashboard.datetime(2024, 2, 1),
        "end_date": admin_dashboard.datetime(2024, 3, 1),
        "standardized_start_epoch": 1706725800.0,
        "standardized_end_epoch": 1709231400.0,
    }
    assert dashboard["period"]["start_date"] == "2024-02-01T00:00:00"
    assert dashboard["period"]["end_date"] == "2024-03-01T00:00:00"

    date_scoped_markers = (
        "/* summary */",
        "/* sales_pipeline */",
        "/* hot_lead */",
        "/* monthly_sales */",
        "/* leads_by_source */",
        "/* lead_conversion */",
        "/* sales_by_product */",
        "/* payment_status */",
        "/* recent_sales */",
        "/* recent_leads */",
    )
    for marker in date_scoped_markers:
        query_index = next(
            index
            for index, query in enumerate(test_engine.connection.executed_queries)
            if marker in query
        )
        assert test_engine.connection.executed_parameters[query_index] == expected_parameters

    summary_query = next(
        query for query in test_engine.connection.executed_queries
        if "/* summary */" in query
    )
    normalized_summary_query = " ".join(summary_query.split())
    assert "from public.users as person where person.user_type_id = 3" in normalized_summary_query
    assert "person.created_at >= :start_date" in normalized_summary_query
    assert "person.created_at < :end_date" in normalized_summary_query
    assert "from public.users as person where person.user_type_id = 2" in normalized_summary_query
    assert "from public.products as product" in normalized_summary_query
    assert "product.created_at >= :start_date" in normalized_summary_query
    assert "product.created_at < :end_date" in normalized_summary_query

    conversion_query = next(
        query for query in test_engine.connection.executed_queries
        if "/* lead_conversion */" in query
    )
    assert "la.assigned_at >= :start_date and la.assigned_at < :end_date" in " ".join(
        conversion_query.split()
    )
