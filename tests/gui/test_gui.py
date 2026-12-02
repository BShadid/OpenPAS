"""Product configuration GUI: editing a draft, validating it and publishing it."""

from __future__ import annotations

import hashlib
import tomllib
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openpas.casefile import load_case
from openpas.gui import catalog, schema
from openpas.gui.checks import check_product
from openpas.gui.impact import run_case, save_report, saved_report, validate
from openpas.gui.publish import publish
from openpas.gui.workspace import Workspace, WorkspaceError
from openpas.product.loader import load_product
from openpas.reference import LEDGER_HORIZON, ledger_csv, observed

SECTION_IDS = [s.id for s in schema.SECTIONS]


def _tree_hash(folder: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            h.update(p.name.encode() + p.read_bytes())
    return h.hexdigest()


def _new_draft(client: TestClient, version: int = 2) -> str:
    r = client.post(f"/products/opas-fia-piv/{version}/draft", follow_redirects=False)
    assert r.status_code == 303
    return str(r.headers["location"])


def _rider_form(**changes: str) -> dict[str, str | list[str]]:
    form: dict[str, str | list[str]] = {
        "module": "piv_lifetime_income@1",
        "piv_bonus": "0.20",
        "piv_credit_multiplier": "2.0",
        "charge_annual_rate": "0.007",
        "max_charge_annual_rate": "0.015",
        "min_election_age": "50",
        "max_election_age": "90",
        "death_piv_wait_years": "5",
        "income_frequencies": ["annual", "semiannual", "quarterly", "monthly", "biweekly"],
        "income_payments_reduce_piv": "on",
        "income_never_decreases": "on",
    }
    form.update(changes)
    return form


def test_pages_render(client: TestClient) -> None:
    for url in ["/", "/products/opas-fia-piv/1", "/products/opas-fia-piv/2", "/modules"]:
        assert client.get(url).status_code == 200, url
    for m in catalog.modules():
        assert client.get(f"/modules/{m.name}").status_code == 200, m.name
    draft = _new_draft(client)
    assert client.get(draft).status_code == 200
    assert client.get(f"{draft}/raw").status_code == 200
    for sid in SECTION_IDS:
        assert client.get(f"{draft}/sections/{sid}").status_code == 200, sid


def test_edit_keeps_comments_and_leaves_published_version_alone(
    client: TestClient, ws: Workspace
) -> None:
    v2 = ws.version("opas-fia-piv", 2).path
    before = _tree_hash(v2)
    draft_url = _new_draft(client)
    r = client.post(f"{draft_url}/sections/rider", data=_rider_form(piv_bonus="0.25"))
    assert r.status_code == 200 and "Saved to the draft" in r.text
    draft = ws.drafts()[0]
    text = draft.text("product.toml")
    assert 'piv_bonus = "0.25"' in text and "[Changed in draft]" in text
    # Untouched lines keep their notes; the frequency order is not a change.
    assert "[Confirmed] PIV rate = AV rate x 2.0" in text
    assert 'max_charge_annual_rate = "0.015"' in text  # kept when the rider form is saved
    assert text.count("[Changed in draft]") == 1
    assert str(load_product(draft.path).rider.piv_bonus) == "0.25"
    assert _tree_hash(v2) == before


def test_bad_input_is_not_saved(client: TestClient, ws: Workspace) -> None:
    draft_url = _new_draft(client)
    original = ws.drafts()[0].text("product.toml")
    r = client.post(f"{draft_url}/sections/rider", data=_rider_form(piv_bonus="twenty"))
    assert r.status_code == 400 and "Number expected" in r.text
    r = client.post(f"{draft_url}/sections/rider", data=_rider_form(module="no_such@1"))
    assert r.status_code == 400
    assert ws.drafts()[0].text("product.toml") == original


def test_optional_section_can_be_switched_off(client: TestClient, ws: Workspace) -> None:
    draft_url = _new_draft(client)
    r = client.post(f"{draft_url}/sections/mva", data={})  # "_present" unticked
    assert r.status_code == 200
    assert load_product(ws.drafts()[0].path).mva is None


def test_row_edits_and_load_errors_are_shown(client: TestClient, ws: Workspace) -> None:
    draft_url = _new_draft(client)
    bands = [("50", "59", "0.045", "0.040"), ("61", "89", "0.06", "0.055")]  # gap at 60
    form: dict[str, list[str]] = {"_row": []}
    for i, (lo, hi, single, joint) in enumerate(bands):
        token = str(i * 7)  # tokens need not be consecutive
        form["_row"].append(token)
        form.update(
            {
                f"{token}.min_age": [lo],
                f"{token}.max_age": [hi],
                f"{token}.single": [single],
                f"{token}.joint": [joint],
            }
        )
    r = client.post(f"{draft_url}/sections/payout", data=form)
    assert r.status_code == 200 and "does not load" in r.text and "gap or overlap" in r.text
    rows = ws.drafts()[0].data("product.toml")["rider"]["payout_rates"]
    assert [b["min_age"] for b in rows] == [50, 61]


def test_declared_rates_rows_round_trip(ws: Workspace) -> None:
    draft = ws.create_draft("opas-fia-piv", 2)
    section = schema.SECTIONS_BY_ID["rates"]
    fields = schema.fields_for(section, catalog.declared_parameters())
    data = schema.read_section(draft.data("rates.toml"), section, fields)
    form: dict[str, list[str]] = {"_row": []}
    for i, row in enumerate(data.rows):
        form["_row"].append(str(i))
        for k, v in row.items():
            form[f"{i}.{k}"] = [v]
    form["_row"].append("99")
    form.update(
        {
            "99.strategy": ["PTP_CAP"],
            "99.effective_from": ["2030-01-01"],
            "99.parameters.cap": ["0.045"],
        }
    )
    choices = {"strategy": ["PTP_CAP", "FIXED"]}
    _, parsed, errors = schema.parse_form(section, fields, lambda n: form.get(n, []), choices)
    assert not errors
    doc = draft.document("rates.toml")
    assert schema.apply(doc, section, fields, parsed)
    ws.write_draft_file(draft, "rates.toml", doc.as_string())
    product = load_product(draft.path)
    assert str(product.declared("PTP_CAP", date(2030, 6, 1))["cap"]) == "0.045"
    assert "Declared renewal rates" in draft.text("rates.toml")  # header comment kept


def test_unchanged_draft_cannot_be_published(ws: Workspace) -> None:
    draft = ws.create_draft("opas-fia-piv", 2)
    report = validate(ws, draft)
    assert not report.ok
    assert any("same as the version" in b for b in report.blocking)
    assert [c.status for c in report.cases] == ["unchanged"] * 3


def test_checks_catch_unregistered_modules_and_missing_market_data(ws: Workspace) -> None:
    draft = ws.create_draft("opas-fia-piv", 2)
    text = draft.text("product.toml").replace(
        'method = "fixed_declared@1"', 'method = "fixed_declared@9"'
    )
    text = text.replace('reference_rate = "MADEUP_TSY10"', 'reference_rate = "NOPE"')
    ws.write_draft_file(draft, "product.toml", text)
    findings = check_product(load_product(draft.path), ws.index_names())
    assert any("fixed_declared@9" in e for e in findings.errors)
    assert any("NOPE" in e for e in findings.errors)


def test_full_flow_publishes_a_new_locked_version(client: TestClient, ws: Workspace) -> None:
    v2 = ws.version("opas-fia-piv", 2).path
    before = _tree_hash(v2)
    draft_url = _new_draft(client)
    client.post(f"{draft_url}/sections/rider", data=_rider_form(piv_bonus="0.25"))
    r = client.post(f"{draft_url}/validate")
    assert r.status_code == 200 and "Fix these before publishing" not in r.text
    # Plain-language report: setting by its label, values formatted, a change column.
    assert "PIV bonus" in r.text and "25% (0.25)" in r.text
    assert "Protected Income Value (PIV)" in r.text
    assert "120,000.00" in r.text and "125,000.00" in r.text and "+5,000.00 (+4.17%)" in r.text

    # Publishing needs a name and a note.
    r = client.post(f"{draft_url}/publish", data={"author": "", "note": "x", "add_cases": "on"})
    assert r.status_code == 400 and "Enter your name" in r.text

    r = client.post(
        f"{draft_url}/publish",
        data={"author": "Tester", "note": "Raise the PIV bonus to 25%", "add_cases": "on"},
    )
    assert r.status_code == 200 and "Version 3 is published" in r.text
    v3 = ws.version("opas-fia-piv", 3)
    product = load_product(v3.path)
    assert product.version == 3 and str(product.rider.piv_bonus) == "0.25"
    assert v3.release is not None and v3.release["published_by"] == "Tester"
    assert v3.release["based_on"] == 2
    assert "[Changed in v3]" in (v3.path / "product.toml").read_text()
    assert (v3.path / "validation-report.md").exists()
    assert _tree_hash(v2) == before
    assert ws.drafts() == []

    # The copied reference contracts pin version 3 and match the engine.
    new_cases = ws.reference_cases("OPAS-FIA-PIV", 3)
    assert len(new_cases) == 3
    market = ws.market()
    for path in new_cases:
        case = load_case(path)
        assert case.contract.product_version == 3
        for exp in case.expected:
            exp = dict(exp)
            as_of = exp.pop("as_of")
            known_at = exp.pop("known_at", None)
            exp.pop("note", None)
            got = observed(run_case(case, product, market, as_of, known_at))
            assert {k: str(v) for k, v in exp.items()} == {k: got[k] for k in exp}
        ledger = ws.s.ledgers_dir / f"{path.stem}.csv"
        assert ledger.read_text() == ledger_csv(run_case(case, product, market, LEDGER_HORIZON))


def test_publish_refuses_a_draft_changed_after_validation(ws: Workspace) -> None:
    draft = ws.create_draft("opas-fia-piv", 2)
    text = draft.text("product.toml").replace('piv_bonus = "0.20"', 'piv_bonus = "0.25"')
    ws.write_draft_file(draft, "product.toml", text)
    save_report(draft, validate(ws, draft))
    assert saved_report(draft) is not None
    ws.write_draft_file(draft, "product.toml", text.replace('"0.25"', '"0.30"'))
    with pytest.raises(WorkspaceError, match="Validate it again"):
        publish(ws, draft, "Tester", "note")
    assert not (ws.s.products_dir / "opas-fia-piv" / "3").exists()


def test_publish_refuses_when_the_version_was_taken(ws: Workspace) -> None:
    drafts = []
    for bonus in ("0.25", "0.30"):
        d = ws.create_draft("opas-fia-piv", 2)
        text = d.text("product.toml").replace('piv_bonus = "0.20"', f'piv_bonus = "{bonus}"')
        ws.write_draft_file(d, "product.toml", text)
        save_report(d, validate(ws, d))
        drafts.append(d)
    publish(ws, drafts[0], "A", "first", add_reference_cases=False)
    with pytest.raises(WorkspaceError, match="published by someone else"):
        publish(ws, drafts[1], "B", "second", add_reference_cases=False)
    # Validating again moves the second draft to version 4.
    save_report(drafts[1], validate(ws, drafts[1]))
    assert publish(ws, drafts[1], "B", "second", add_reference_cases=False).version == 4
    assert (
        tomllib.loads((ws.s.products_dir / "opas-fia-piv" / "4" / "product.toml").read_text())[
            "product"
        ]["version"]
        == 4
    )


def test_cross_site_posts_and_bad_names_are_refused(client: TestClient) -> None:
    r = client.post("/products/opas-fia-piv/2/draft", headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert client.get("/drafts/..%2F..%2Fetc").status_code in (400, 404)
    assert client.get("/products/..%2Fx/1").status_code in (400, 404)


def test_raw_editor_refuses_invalid_toml(client: TestClient, ws: Workspace) -> None:
    draft_url = _new_draft(client)
    original = ws.drafts()[0].text("product.toml")
    r = client.post(
        f"{draft_url}/raw", data={"product_toml": "[product\n", "rates_toml": "x = 1\n"}
    )
    assert r.status_code == 400 and "Nothing was saved" in r.text
    assert ws.drafts()[0].text("product.toml") == original


def test_setting_changes_use_form_labels() -> None:
    from openpas.gui.present import setting_changes

    product = {
        "product": {"code": "X", "version": 1, "name": "n"},
        "rider": {
            "piv_bonus": "0.20",
            "payout_rates": [{"min_age": 50, "max_age": 59, "single": "0.04", "joint": "0.035"}],
        },
        "surrender_charges": {"by_contract_year": ["0.10", "0.09"]},
    }
    changed = {
        "product": {"code": "X", "version": 2, "name": "n"},
        "rider": {
            "piv_bonus": "0.25",
            "payout_rates": [
                {"min_age": 50, "max_age": 59, "single": "0.045", "joint": "0.035"},
                {"min_age": 60, "max_age": 89, "single": "0.05", "joint": "0.045"},
            ],
        },
        "surrender_charges": {"by_contract_year": ["0.10", "0.08"]},
        "mva": {"enabled": True, "spread": "0.0025"},
    }
    rates = {"rate": []}
    got = {
        (c.section, c.setting): (c.before, c.after)
        for c in setting_changes(
            {"product.toml": product, "rates.toml": rates},
            {"product.toml": changed, "rates.toml": rates},
        )
    }
    assert got[("Income rider", "PIV bonus")] == ("20% (0.20)", "25% (0.25)")
    assert got[("Surrender charges", "Year 2")] == ("9% (0.09)", "8% (0.08)")
    assert got[("Payout percentages", "Ages 50 to 59: Single life")] == (
        "4% (0.04)",
        "4.5% (0.045)",
    )
    assert ("Payout percentages", "Ages 60 to 89 (added)") in got
    assert got[("Market Value Adjustment", "Section")] == ("Not included", "Included")
    assert not any(k[1] == "Version" for k in got)


def test_value_formatting() -> None:
    from openpas.gui.present import change, format_value, nice_date

    assert format_value("account_value", "150947.46") == "150,947.46"
    assert format_value("locked_payout_rate", "0.055") == "5.5%"
    assert format_value("next_income_date", "2023-03-15") == "Mar 15, 2023"
    assert format_value("annual_income", "") == "-"
    assert change("account_value", "100.00", "90.00") == "-10.00 (-10.00%)"
    assert change("locked_payout_rate", "0.05", "0.055") == "+50 bp"
    assert change("status", "active", "surrendered") == ""
    assert nice_date("2019-07-15") == "Jul 15, 2019"


def test_formula_changes_show_both_modules_and_the_code_difference(
    monkeypatch: pytest.MonkeyPatch, ws: Workspace
) -> None:
    import dataclasses

    from openpas import registry
    from openpas.engine import crediting

    def monthly_v2(strategy: object, declared: dict, market: object, start: object, end: object):  # type: ignore[no-untyped-def,type-arg]
        """Declared rate compounded monthly."""
        return (1 + declared["rate"] / 12) ** 12 - 1

    monkeypatch.setitem(crediting.CREDITING_METHODS, "fixed_declared@2", monthly_v2)
    spec = dataclasses.replace(
        registry.MODULES["fixed_declared@1"],
        name="fixed_declared@2",
        title="Fixed account, compounded monthly",
        implementation=monthly_v2,
    )
    monkeypatch.setitem(registry.MODULES, "fixed_declared@2", spec)

    draft = ws.create_draft("opas-fia-piv", 2)
    text = draft.text("product.toml").replace(
        'method = "fixed_declared@1"', 'method = "fixed_declared@2"'
    )
    ws.write_draft_file(draft, "product.toml", text)
    report = validate(ws, draft)
    assert report.ok, report.blocking
    assert len(report.logic) == 1
    lc = report.logic[0]
    assert lc["where"] == "Strategy FIXED: crediting method"
    assert (lc["before"], lc["after"]) == ("fixed_declared@1", "fixed_declared@2")
    assert lc["after_summary"] == "Fixed account, compounded monthly"
    assert any("compounded monthly" in line for line in lc["code_diff"])
    assert report.changed_cases  # the new formula moves results


def test_small_changes_are_not_shown_as_zero_percent() -> None:
    from openpas.gui.present import change

    assert change("account_value", "88183.51", "88124.97") == "-58.54 (-0.07%)"
    assert change("account_value", "130177.50", "130175.63") == "-1.87 (-<0.01%)"
