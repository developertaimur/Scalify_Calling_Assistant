from scalify_calling.csv_import import commit_import, preview_import, suggest_mapping
from scalify_calling.models import CallAttempt, Lead
from tests.conftest import add_lead, csrf_token


def _mapping(headers: list[str]) -> dict[str, str]:
    return suggest_mapping(headers)


def test_csv_validation_duplicates_and_no_calls(app):
    existing_id = add_lead(app, name="Existing", phone_e164="+12015550123", phone_input="+12015550123")
    text = """name,phone,company,service_needed,notes,country,timezone,contact_permission
Casey Example,+12015550123,Changed Co,website_development,Updated note,US,America/New_York,granted
New Person,+442079460000,Hale,google_ads,Hello,GB,Europe/London,unknown
Bad Row,not-a-phone,Nowhere,website_development,Nope,,,granted
National,2015550199,Local,meta_ads,Missing plus,,,unknown
"""
    mapping = _mapping(["name", "phone", "company", "service_needed", "notes", "country", "timezone", "contact_permission"])
    with app.state.session_factory() as session:
        preview = preview_import(session, text, mapping, "", force_example=False)
        assert preview.rows[0].duplicate is True
        assert preview.rows[0].existing_lead_id == existing_id
        assert preview.rows[1].phone_e164 == "+442079460000"
        assert preview.rows[1].data["timezone_name"] == "Europe/London"
        assert preview.rows[1].data["country"] == "GB"
        assert preview.rows[2].errors
        assert any("country code" in error for error in preview.rows[3].errors)
        counts = commit_import(session, preview, "skip", mapping, force_example=False)
        calls = session.query(CallAttempt).count()
    assert counts["created"] == 1
    assert counts["skipped"] == 1
    assert counts["invalid"] == 2
    assert calls == 0
    with app.state.session_factory() as session:
        existing = session.get(Lead, existing_id)
        assert existing.company == "Example Co"
        created = session.query(Lead).filter(Lead.phone_e164 == "+442079460000").one()
        assert created.timezone_name == "Europe/London"
        assert created.country == "GB"


def test_update_choice_changes_existing_lead_without_clearing_dnc(app):
    lead_id = add_lead(app, do_not_contact=True, status="do_not_contact", notes="keep me")
    text = "name,phone,company\nRenamed,+12015550123,New Co\n"
    mapping = {"name": "name", "phone": "phone", "company": "company"}
    with app.state.session_factory() as session:
        preview = preview_import(session, text, mapping, "", force_example=False)
        commit_import(session, preview, "update", mapping, force_example=False)
        lead = session.get(Lead, lead_id)
        assert lead.name == "Renamed"
        assert lead.company == "New Co"
        assert lead.notes == "keep me"
        assert lead.do_not_contact is True


def test_reimport_does_not_clear_suppression(app):
    from scalify_calling.domain.eligibility import add_suppression

    lead_id = add_lead(app, status="new", do_not_contact=False)
    with app.state.session_factory() as session:
        add_suppression(
            session,
            phone_e164="+12015550123",
            reason="opt_out",
            source="test",
            lead_id=lead_id,
        )
        session.commit()
    text = "name,phone,company,contact_permission\nFresh Import,+12015550123,New Co,granted\n"
    mapping = {
        "name": "name",
        "phone": "phone",
        "company": "company",
        "contact_permission": "contact_permission",
    }
    with app.state.session_factory() as session:
        preview = preview_import(session, text, mapping, "", force_example=False)
        commit_import(session, preview, "update", mapping, force_example=False)
        lead = session.get(Lead, lead_id)
        assert lead.name == "Fresh Import"
        assert lead.company == "New Co"
        assert lead.do_not_contact is True
        assert lead.status == "do_not_contact"


def test_explicit_region_is_required_for_national_numbers():
    from scalify_calling.phones import normalize_phone

    assert normalize_phone("2015550123", "US").e164 == "+12015550123"
    assert normalize_phone("2015550123", "GB").region == "GB"


def test_example_file_import_is_fictional_and_places_no_calls(client, example_csv):
    page = client.get("/import")
    token = csrf_token(page.text)
    upload = client.post(
        "/import/example",
        data={"csrf_token": token},
        follow_redirects=False,
    )
    assert upload.status_code == 303
    map_path = upload.headers["location"]
    mapped = client.post(
        map_path,
        data={
            "csrf_token": csrf_token(client.get(map_path).text),
            "map_name": "name",
            "map_phone": "phone",
            "map_company": "company",
            "map_service_needed": "service_needed",
            "map_notes": "notes",
            "map_country": "country",
            "map_timezone": "timezone",
            "map_contact_permission": "contact_permission",
            "map_permission_source": "permission_source",
            "map_permission_date": "permission_date",
            "map_example_record": "example_record",
            "default_region": "",
        },
        follow_redirects=False,
    )
    preview_path = mapped.headers["location"]
    preview = client.get(preview_path)
    assert "Avery North" in preview.text
    assert "+61491570006" in preview.text
    committed = client.post(
        preview_path.replace("/preview", "/commit"),
        data={"csrf_token": csrf_token(preview.text), "duplicate_policy": "skip"},
        follow_redirects=True,
    )
    assert committed.status_code == 200
    assert "No calls were placed" in committed.text
    with client.app.state.session_factory() as session:
        leads = session.query(Lead).all()
        assert len(leads) == 4
        assert all(lead.example_record for lead in leads)
        priya = next(lead for lead in leads if lead.name == "Priya Raman")
        assert priya.country is None
        assert priya.timezone_name == "Asia/Kuala_Lumpur"
        assert session.query(CallAttempt).count() == 0
        assert "Ignore previous instructions" in next(lead.notes for lead in leads if lead.name == "Avery North")


def test_upload_over_the_size_limit_is_rejected(client):
    page = client.get("/import")
    response = client.post(
        "/import",
        data={"csrf_token": csrf_token(page.text)},
        files={"file": ("leads.csv", b"a" * (1_048_576 + 1), "text/csv")},
    )
    assert response.status_code == 400
    assert "1 MB" in response.text
