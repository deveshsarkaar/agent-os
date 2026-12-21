"""Company overview + integrations API contract for the Ghar Leads demo."""


def test_bootstrap_has_company_and_real_estate_roster(client):
    body = client.get("/api/bootstrap").json()
    assert body["company"]["name"] == "Ghar Leads"
    assert body["company"]["brand_name"] == "Ghar Leads"
    assert body["company"]["pack_key"] == "real_estate"
    assert body["company"]["initials"] == "GL"
    assert len(body["agents"]) == 30
    counts = {}
    for agent in body["agents"]:
        counts[agent["department"]] = counts.get(agent["department"], 0) + 1
        assert agent["gender"] in ("male", "female")
        assert agent["voice"]
    assert counts == {"leads": 5, "calling": 5, "followup": 5, "crm": 5,
                      "outreach": 5, "content": 5}
    for field in ("departments", "connectors", "templates", "pending"):
        assert field in body


def test_company_overview_shape_and_db_numbers(client):
    body = client.get("/api/company/overview?days=30").json()
    assert body["company"]["brand_name"] == "Ghar Leads"
    depts = {d["key"]: d for d in body["departments"]}
    assert depts["leads"]["count"] == 5
    assert depts["calling"]["count"] == 5
    assert depts["content"]["name"] == "Content"
    business = body["business"]
    assert business["revenue_currency"] == "INR"
    assert business["revenue_amount"] is None or \
        isinstance(business["revenue_amount"], (int, float))
    assert isinstance(business["leads_total"], int)
    assert len(business["leads_by_day"]) == 30
    assert sum(d["count"] for d in business["leads_by_day"]) == \
        business["leads_total"]
    assert body["campaigns"]["active_count"] >= 0
    assert isinstance(body["campaigns"]["items"], list)
    assert isinstance(body["recent_activity"], list)
    assert body["quick_actions"]


def test_integrations_catalog_grouped_and_honest(client):
    body = client.get("/api/integrations").json()
    items = body["integrations"]
    assert body["count"] == len(items) >= 50
    by_dept = {}
    for item in items:
        by_dept.setdefault(item["department"], []).append(item)
        assert item["kind"] in ("auth", "api_key", "mcp")
        assert item["website"].startswith("http")
        assert isinstance(item["implemented"], bool)
        assert item["status"] in ("connected", "unconnected")
    assert len(by_dept["calling"]) == 12
    assert {i["key"] for i in by_dept["sales"]} >= {"hubspot", "razorpay"}
    only = client.get("/api/integrations?department=content").json()
    assert only["integrations"]
    assert all(i["department"] == "content" for i in only["integrations"])


def test_activity_department_follows_workflow():
    from app.company.routes import _workflow_department
    assert _workflow_department("it_lead_research") == "lead_research"
    assert _workflow_department("it_outreach") == "outreach"
    assert _workflow_department("it_calling") == "calling"
    assert _workflow_department("it_sales") == "sales"
    assert _workflow_department("it_content") == "content"
    assert _workflow_department("re_leads") == "leads"
    assert _workflow_department("re_calling") == "calling"
    assert _workflow_department("re_followup") == "followup"
    assert _workflow_department("re_crm") == "crm"
    assert _workflow_department("lead_response") == "sales"
