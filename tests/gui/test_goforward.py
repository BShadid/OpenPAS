"""Go-forward rate changes: new declared rates for versions already in force."""

from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from openpas.casefile import load_case
from openpas.gui import goforward
from openpas.gui.impact import compare_case, run_case
from openpas.gui.workspace import Workspace, WorkspaceError
from openpas.product.loader import load_product
from openpas.reference import LEDGER_HORIZON, ledger_csv, observed

TODAY = date(2026, 12, 2)


def _cap_row(effective: str = "2030-01-01", cap: str = "0.045") -> goforward.RateRow:
    return goforward.RateRow("PTP_CAP", effective, {"cap": cap})


def _assert_reference_suite_passes(ws: Workspace) -> None:
    """The same checks CI runs, against the workspace copy."""
    market = ws.market()
    for path in sorted(ws.s.cases_dir.glob("*.toml")):
        case = load_case(path)
        c = case.contract
        product = load_product(ws.s.products_dir / c.product_code.lower() / str(c.product_version))
        for exp in case.expected:
            exp = dict(exp)
            as_of = exp.pop("as_of")
            known_at = exp.pop("known_at", None)
            if known_at is not None and not isinstance(known_at, datetime):
                known_at = datetime.combine(known_at, time(23, 59, 59))
            exp.pop("note", None)
            got = observed(run_case(case, product, market, as_of, known_at))
            assert {k: str(v) for k, v in exp.items()} == {k: got[k] for k in exp}, path.name
        stored = (ws.s.ledgers_dir / f"{path.stem}.csv").read_text()
        assert stored == ledger_csv(run_case(case, product, market, LEDGER_HORIZON)), path.name


def test_full_flow_through_the_gui(client: TestClient, ws: Workspace) -> None:
    folder = ws.s.products_dir / "opas-fia-piv"
    before = {v: (folder / str(v) / "rates.toml").read_text() for v in (1, 2)}
    assert client.get("/products/opas-fia-piv/rates/change").status_code == 200
    r = client.post(
        "/products/opas-fia-piv/rates/change",
        data={
            "_row": ["0"],
            "0.strategy": "PTP_CAP",
            "0.effective_from": "2030-01-01",
            "0.parameters.cap": "0.045",
            "versions": ["1", "2"],
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    report = client.get(r.headers["location"])
    assert report.status_code == 200
    assert "Nothing dated before Jan 1, 2030 changes" in report.text
    assert "4.5% (0.045)" in report.text

    plan_url = r.headers["location"]
    r = client.post(f"{plan_url}/apply", data={"author": "", "note": "x"})
    assert r.status_code == 400 and "Enter your name" in r.text
    r = client.post(f"{plan_url}/apply", data={"author": "Tester", "note": "2030 renewal caps"})
    assert r.status_code == 200 and "The new rates are in place" in r.text

    for v in (1, 2):
        text = (folder / str(v) / "rates.toml").read_text()
        assert text.startswith(before[v].rstrip("\n"))  # existing rows untouched
        assert "2030 renewal caps" in text
        product = load_product(folder / str(v))
        assert str(product.declared("PTP_CAP", date(2030, 1, 15))["cap"]) == "0.045"
        assert str(product.declared("PTP_CAP", date(2029, 12, 31))["cap"]) == "0.0500"
        assert len(list((folder / str(v) / "changes").glob("*.toml"))) == 1
    # Test policies whose later results moved were updated, and CI's checks still pass.
    _assert_reference_suite_passes(ws)
    assert not list(ws.s.rate_changes_dir.glob("*"))


def test_effective_date_must_be_in_the_future(ws: Workspace) -> None:
    plan = goforward.check(ws, "opas-fia-piv", [1, 2], [_cap_row("2026-12-02")], today=TODAY)
    assert not plan.ok
    assert any("must be after today" in b for b in plan.blocking)


def test_parameters_must_match_the_crediting_method(ws: Workspace) -> None:
    row = goforward.RateRow("FIXED", "2030-01-01", {"cap": "0.03"})
    plan = goforward.check(ws, "opas-fia-piv", [2], [row], today=TODAY)
    assert not plan.ok
    assert any("needs rate" in b for b in plan.blocking)


def test_guaranteed_minimum_is_enforced(ws: Workspace) -> None:
    plan = goforward.check(ws, "opas-fia-piv", [2], [_cap_row(cap="0.005")], today=TODAY)
    assert not plan.ok
    assert any("guaranteed minimum cap" in b for b in plan.blocking)


def test_a_change_to_the_past_is_detected(ws: Workspace) -> None:
    """compare_case flags results before the cutoff that moved (here a PIV bonus change)."""
    path = ws.reference_cases("OPAS-FIA-PIV", 2)[0]
    base = ws.load_version("opas-fia-piv", 2)
    draft = ws.create_draft("opas-fia-piv", 2)
    text = draft.text("product.toml").replace('piv_bonus = "0.20"', 'piv_bonus = "0.25"')
    ws.write_draft_file(draft, "product.toml", text)
    after = load_product(draft.path)
    impact = compare_case(path, base, after, ws.market(), ws.s.root, cutoff=date(2030, 1, 1))
    assert impact.changed_before_cutoff
    assert "transaction history" in impact.changed_before_cutoff


def test_apply_refuses_if_rates_changed_since_the_check(ws: Workspace) -> None:
    plan = goforward.check(ws, "opas-fia-piv", [2], [_cap_row()], today=TODAY)
    assert plan.ok, plan.blocking
    goforward.save(ws, plan)
    rates: Path = ws.s.products_dir / "opas-fia-piv" / "2" / "rates.toml"
    rates.write_text(rates.read_text() + "\n# edited by hand\n")
    with pytest.raises(WorkspaceError, match="changed since the check"):
        goforward.apply(ws, plan.id, "Tester", "note", today=TODAY)


def test_rider_charge_change_through_the_gui(client: TestClient, ws: Workspace) -> None:
    folder = ws.s.products_dir / "opas-fia-piv"
    v1_before = (folder / "1" / "rates.toml").read_text()
    r = client.post(
        "/products/opas-fia-piv/rates/change",
        data={
            "_row": ["0"],
            "charge_effective_from": "2030-01-01",
            "charge_annual_rate": "0.0085",
            "versions": ["1", "2"],
        },
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    report = client.get(r.headers["location"])
    assert "Rider charge" in report.text and "charge 0.85% (0.0085)" in report.text
    assert "no maximum charge" in report.text  # version 1 can't change its charge
    r = client.post(
        f"{r.headers['location']}/apply", data={"author": "Tester", "note": "2030 charge"}
    )
    assert r.status_code == 200, r.text
    assert (folder / "1" / "rates.toml").read_text() == v1_before
    product = load_product(folder / "2")
    assert [str(d.annual_rate) for d in product.rider.charge_declarations] == ["0.0085"]
    _assert_reference_suite_passes(ws)


def test_rider_charge_above_the_maximum_is_refused(ws: Workspace) -> None:
    row = goforward.RateRow("", "2030-01-01", {"annual_rate": "0.02"}, goforward.RIDER_CHARGE)
    plan = goforward.check(ws, "opas-fia-piv", [2], [row], today=TODAY)
    assert not plan.ok
    assert any("guaranteed maximum" in b for b in plan.blocking)


def test_rider_charge_needs_a_version_with_a_maximum(ws: Workspace) -> None:
    row = goforward.RateRow("", "2030-01-01", {"annual_rate": "0.008"}, goforward.RIDER_CHARGE)
    plan = goforward.check(ws, "opas-fia-piv", [1], [row], today=TODAY)
    assert not plan.ok
    assert any("maximum rider charge" in b for b in plan.blocking)
