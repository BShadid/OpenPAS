"""The product configuration web app.

Pages are rendered on the server with plain HTML forms, so the app runs on an
offline machine and needs no JavaScript build. A few lines of JavaScript add and
remove table rows.

[Guess] There is no login yet. The app listens on this machine only by default
and refuses form posts that come from another site.
"""

from __future__ import annotations

import tomllib
from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import tomlkit
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.datastructures import FormData

from openpas.gui import catalog, goforward, present, schema
from openpas.gui.checks import check_product
from openpas.gui.impact import save_report, saved_report, validate
from openpas.gui.publish import publish
from openpas.gui.workspace import (
    PRODUCT_FILES,
    Draft,
    Settings,
    Workspace,
    WorkspaceError,
    try_load,
)

HERE = Path(__file__).parent


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="OpenPAS product configuration", docs_url=None, redoc_url=None)
    ws = Workspace(settings)
    templates = Jinja2Templates(directory=str(HERE / "templates"))
    templates.env.globals["kinds"] = catalog.KINDS
    templates.env.globals.update(
        status_labels=present.STATUS_LABELS,
        value_label=present.value_label,
        format_value=present.format_value,
        change=present.change,
        nice_date=present.nice_date,
        percent_text=goforward.percent_text,
        param_text=goforward.param_text,
    )
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    @app.middleware("http")
    async def same_origin_posts(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            source = request.headers.get("origin") or request.headers.get("referer")
            if source and urlsplit(source).netloc != request.headers.get("host"):
                return PlainTextResponse("Cross-site form posts are refused.", status_code=403)
        return await call_next(request)

    @app.exception_handler(WorkspaceError)
    async def workspace_error(request: Request, exc: WorkspaceError) -> Response:
        return page(request, "error.html", {"message": str(exc)}, status_code=400)

    def page(
        request: Request, name: str, context: dict[str, Any], status_code: int = 200
    ) -> Response:
        return templates.TemplateResponse(request, name, context, status_code=status_code)

    def choices(draft_data: dict[str, Any] | None = None) -> dict[str, list[str]]:
        out = dict(schema.STATIC_CHOICES)
        for kind in catalog.KINDS:
            out[kind] = catalog.names(kind)
        out["index"] = ws.index_names()
        strategies = (draft_data or {}).get("strategies", [])
        out["strategy"] = [str(s.get("id")) for s in strategies if s.get("id")]
        return out

    def section_views(product: dict[str, Any], rates: dict[str, Any]) -> list[dict[str, Any]]:
        params = catalog.declared_parameters()
        views = []
        for s in schema.SECTIONS:
            fields = schema.fields_for(s, params)
            data = schema.read_section(rates if s.file == "rates" else product, s, fields)
            views.append({"section": s, "fields": fields, "data": data})
        return views

    def changed_sections(draft: Draft) -> set[str]:
        base = ws.base_path(draft)
        before = {n: tomllib.loads((base / n).read_text()) for n in PRODUCT_FILES}
        after = {n: draft.data(n) for n in PRODUCT_FILES}
        params = catalog.declared_parameters()
        out = set()
        for s in schema.SECTIONS:
            name = f"{s.file}.toml"
            fields = schema.fields_for(s, params)
            a = schema.read_section(before[name], s, fields)
            b = schema.read_section(after[name], s, fields)
            if s.id == "identity":
                a.values.pop("version", None)
                b.values.pop("version", None)
            if (a.present, a.values, a.rows) != (b.present, b.values, b.rows):
                out.add(s.id)
        return out

    def usage() -> dict[str, list[str]]:
        """Module name -> product versions that use it."""
        used: dict[str, list[str]] = {}
        for pdir in ws.product_dirs():
            for v in ws.versions(pdir):
                product, _ = try_load(v.path)
                if product is None:
                    continue
                label = f"{product.code} v{product.version}"
                names = {s.method for s in product.strategies.values()} | {product.rider.module}
                if product.mva is not None:
                    names.add(product.mva.module)
                for n in names:
                    used.setdefault(n, []).append(label)
        return used

    # ----------------------------------------------------------------- pages

    @app.get("/", response_class=HTMLResponse)
    def home(request: Request) -> Response:
        products = [(p, ws.versions(p)) for p in ws.product_dirs()]
        return page(request, "home.html", {"products": products, "drafts": ws.drafts()})

    @app.get("/products/{product_dir}/{version}", response_class=HTMLResponse)
    def view_version(request: Request, product_dir: str, version: int) -> Response:
        info = ws.version(product_dir, version)
        texts = {n: (info.path / n).read_text() for n in PRODUCT_FILES}
        product, error = try_load(info.path)
        views = []
        if product is not None:
            views = section_views(
                tomllib.loads(texts["product.toml"]), tomllib.loads(texts["rates.toml"])
            )
        cases = ws.reference_cases(info.code, version) if product else []
        report = info.path / "validation-report.md"
        return page(
            request,
            "version.html",
            {
                "info": info,
                "views": views,
                "texts": texts,
                "error": error,
                "cases": cases,
                "report": report.read_text() if report.exists() else None,
                "drafts": [d for d in ws.drafts() if d.product_dir == product_dir],
            },
        )

    @app.post("/products/{product_dir}/{version}/draft")
    def new_draft(product_dir: str, version: int, title: str = Form("")) -> Response:
        draft = ws.create_draft(product_dir, version, title)
        return RedirectResponse(f"/drafts/{draft.id}", status_code=303)

    @app.get("/drafts/{draft_id}", response_class=HTMLResponse)
    def view_draft(request: Request, draft_id: str) -> Response:
        draft = ws.draft(draft_id)
        product, error = try_load(draft.path)
        findings = None
        if product is not None:
            findings = check_product(product, ws.index_names())
        report = saved_report(draft)
        current = report is not None and report.digest == draft.digest()
        return page(
            request,
            "draft.html",
            {
                "draft": draft,
                "load_error": error,
                "findings": findings,
                "sections": schema.SECTIONS,
                "changed": changed_sections(draft),
                "report": report,
                "report_current": current,
            },
        )

    @app.get("/drafts/{draft_id}/sections/{section_id}", response_class=HTMLResponse)
    def edit_section(request: Request, draft_id: str, section_id: str) -> Response:
        draft = ws.draft(draft_id)
        section = _section(section_id)
        fields = schema.fields_for(section, catalog.declared_parameters())
        source = draft.data(f"{section.file}.toml")
        data = schema.read_section(source, section, fields)
        return section_page(request, draft, section, fields, data, {}, saved=False)

    def section_page(
        request: Request,
        draft: Draft,
        section: schema.Section,
        fields: tuple[schema.Field, ...],
        data: schema.FormData,
        errors: dict[str, str],
        saved: bool,
    ) -> Response:
        load_error = try_load(draft.path)[1]
        return page(
            request,
            "section.html",
            {
                "draft": draft,
                "section": section,
                "fields": fields,
                "data": data,
                "errors": errors,
                "choices": choices(draft.data("product.toml")),
                "saved": saved,
                "load_error": load_error,
                "modules": {m.name: m for m in catalog.modules()},
                "sections": schema.SECTIONS,
            },
            status_code=400 if errors else 200,
        )

    @app.post("/drafts/{draft_id}/sections/{section_id}", response_class=HTMLResponse)
    async def save_section(request: Request, draft_id: str, section_id: str) -> Response:
        draft = ws.draft(draft_id)
        section = _section(section_id)
        fields = schema.fields_for(section, catalog.declared_parameters())
        form: FormData = await request.form()

        def values(name: str) -> list[Any]:
            return list(form.getlist(name))

        product_data = draft.data("product.toml")
        shown, parsed, errors = schema.parse_form(section, fields, values, choices(product_data))
        if errors:
            return section_page(request, draft, section, fields, shown, errors, saved=False)
        name = f"{section.file}.toml"
        doc = draft.document(name)
        if schema.apply(doc, section, fields, parsed):
            ws.write_draft_file(draft, name, tomlkit.dumps(doc))
        data = schema.read_section(draft.data(name), section, fields)
        return section_page(request, draft, section, fields, data, {}, saved=True)

    @app.get("/drafts/{draft_id}/raw", response_class=HTMLResponse)
    def raw(request: Request, draft_id: str) -> Response:
        draft = ws.draft(draft_id)
        texts = {n: draft.text(n) for n in PRODUCT_FILES}
        return raw_page(request, draft, texts, None, saved=False)

    def raw_page(
        request: Request, draft: Draft, texts: dict[str, str], error: str | None, saved: bool
    ) -> Response:
        return page(
            request,
            "raw.html",
            {
                "draft": draft,
                "texts": texts,
                "error": error,
                "saved": saved,
                "load_error": try_load(draft.path)[1],
            },
            status_code=400 if error else 200,
        )

    @app.post("/drafts/{draft_id}/raw", response_class=HTMLResponse)
    def save_raw(
        request: Request,
        draft_id: str,
        product_toml: str = Form(...),
        rates_toml: str = Form(...),
    ) -> Response:
        draft = ws.draft(draft_id)
        texts = {"product.toml": product_toml, "rates.toml": rates_toml}
        texts = {k: v.replace("\r\n", "\n") for k, v in texts.items()}
        for name, text in texts.items():
            try:
                tomlkit.parse(text)
            except Exception as exc:
                return raw_page(request, draft, texts, f"{name}: {exc}", saved=False)
        for name, text in texts.items():
            if text != draft.text(name):
                ws.write_draft_file(draft, name, text)
        return raw_page(request, draft, texts, None, saved=True)

    @app.post("/drafts/{draft_id}/validate")
    def run_validation(draft_id: str) -> Response:
        draft = ws.draft(draft_id)
        report = validate(ws, draft)
        save_report(ws.draft(draft_id), report)
        return RedirectResponse(f"/drafts/{draft_id}/report", status_code=303)

    @app.get("/drafts/{draft_id}/report", response_class=HTMLResponse)
    def view_report(request: Request, draft_id: str) -> Response:
        draft = ws.draft(draft_id)
        report = saved_report(draft)
        if report is None:
            return RedirectResponse(f"/drafts/{draft_id}", status_code=303)
        return page(
            request,
            "report.html",
            {"draft": draft, "report": report, "current": report.digest == draft.digest()},
        )

    @app.post("/drafts/{draft_id}/publish", response_class=HTMLResponse)
    def do_publish(
        request: Request,
        draft_id: str,
        author: str = Form(""),
        note: str = Form(""),
        add_cases: str = Form(""),
    ) -> Response:
        draft = ws.draft(draft_id)
        try:
            result = publish(ws, draft, author, note, add_reference_cases=add_cases == "on")
        except WorkspaceError as exc:
            report = saved_report(draft)
            return page(
                request,
                "report.html",
                {
                    "draft": draft,
                    "report": report,
                    "current": report is not None and report.digest == draft.digest(),
                    "publish_error": str(exc),
                    "author": author,
                    "note": note,
                },
                status_code=400,
            )
        files = [str(p.relative_to(ws.s.root)) for p in result.files]
        return page(request, "published.html", {"result": result, "files": files})

    @app.post("/drafts/{draft_id}/delete")
    def delete(draft_id: str) -> Response:
        ws.delete_draft(draft_id)
        return RedirectResponse("/", status_code=303)

    # ------------------------------------------------- go-forward rate changes

    def rate_form_context(product_dir: str) -> dict[str, Any]:
        versions = [v for v in ws.versions(product_dir) if not v.error]
        strategies: dict[str, str] = {}
        current: list[dict[str, Any]] = []
        for v in versions:
            data = tomllib.loads((v.path / "product.toml").read_text())
            rates = tomllib.loads((v.path / "rates.toml").read_text()).get("rate", [])
            for st in data.get("strategies", []):
                strategies.setdefault(str(st["id"]), str(st["method"]))
                rows = [r for r in rates if r["strategy"] == st["id"]]
                if rows:
                    latest = max(rows, key=lambda r: r["effective_from"])
                    current.append(
                        {
                            "version": v.version,
                            "strategy": st["id"],
                            "from": present.nice_date(latest["effective_from"].isoformat()),
                            "rate": ", ".join(
                                f"{k} {present.percent(Decimal(str(val)))}"
                                for k, val in latest["parameters"].items()
                            ),
                        }
                    )
            charges = tomllib.loads((v.path / "rates.toml").read_text()).get("rider_charge", [])
            rider = data.get("rider", {})
            if charges:
                latest_c = max(charges, key=lambda r: r["effective_from"])
                when, rate = latest_c["effective_from"].isoformat(), latest_c["annual_rate"]
            else:
                when, rate = "", rider.get("charge_annual_rate")
            if rate is not None:
                maximum = rider.get("max_charge_annual_rate")
                current.append(
                    {
                        "version": v.version,
                        "strategy": "Rider charge",
                        "from": present.nice_date(when) if when else "issue",
                        "rate": present.percent(Decimal(str(rate)))
                        + (
                            f" (maximum {present.percent(Decimal(str(maximum)))})"
                            if maximum is not None
                            else " (fixed: no maximum set)"
                        ),
                    }
                )
        section = schema.SECTIONS_BY_ID["rates"]
        return {
            "product_dir": product_dir,
            "code": versions[-1].code if versions else product_dir.upper(),
            "versions": versions,
            "strategies": strategies,
            "modules": {m.name: m for m in catalog.modules()},
            "current": current,
            "fields": schema.fields_for(section, catalog.declared_parameters()),
            "choices": {"strategy": list(strategies)},
        }

    @app.get("/products/{product_dir}/rates/change", response_class=HTMLResponse)
    def rate_change_form(request: Request, product_dir: str) -> Response:
        ctx = rate_form_context(product_dir)
        ctx.update(
            rows=[{f.key: "" for f in ctx["fields"]}],
            chosen=[v.version for v in ctx["versions"]],
            errors={},
            charge={"effective_from": "", "annual_rate": ""},
        )
        return page(request, "rate_change_form.html", ctx)

    @app.post("/products/{product_dir}/rates/change", response_class=HTMLResponse)
    async def rate_change_check(request: Request, product_dir: str) -> Response:
        ctx = rate_form_context(product_dir)
        form: FormData = await request.form()
        section = schema.SECTIONS_BY_ID["rates"]
        shown, parsed, errors = schema.parse_form(
            section, ctx["fields"], lambda n: list(form.getlist(n)), ctx["choices"]
        )
        chosen = [int(str(v)) for v in form.getlist("versions") if str(v).isdigit()]
        charge = {
            "effective_from": str(form.get("charge_effective_from") or "").strip(),
            "annual_rate": str(form.get("charge_annual_rate") or "").strip(),
        }
        charge_row = None
        if any(charge.values()):
            try:
                if not Decimal(charge["annual_rate"]).is_finite():
                    raise ValueError
                date.fromisoformat(charge["effective_from"])
                charge_row = goforward.RateRow(
                    strategy="",
                    effective_from=charge["effective_from"],
                    parameters={"annual_rate": charge["annual_rate"]},
                    kind=goforward.RIDER_CHARGE,
                )
            except (ArithmeticError, ValueError):
                errors["charge"] = "Give a date and a charge such as 0.0085."
        if errors or not (parsed or charge_row):
            ctx.update(
                rows=shown.rows or [{f.key: "" for f in ctx["fields"]}],
                chosen=chosen,
                charge=charge,
            )
            ctx["errors"] = errors or {"_rows": "Add at least one rate or a rider charge."}
            return page(request, "rate_change_form.html", ctx, status_code=400)
        rows = [
            goforward.RateRow(
                strategy=str(r["strategy"]),
                effective_from=r["effective_from"].isoformat(),
                parameters={
                    k.split(".", 1)[1]: str(v)
                    for k, v in r.items()
                    if k.startswith("parameters.") and v is not None
                },
            )
            for r in parsed or []
            if isinstance(r, dict)
        ]
        if charge_row is not None:
            rows.append(charge_row)
        plan = goforward.check(ws, product_dir, chosen, rows)
        goforward.save(ws, plan)
        return RedirectResponse(f"/rate-changes/{plan.id}", status_code=303)

    @app.get("/rate-changes/{plan_id}", response_class=HTMLResponse)
    def rate_change_report(request: Request, plan_id: str) -> Response:
        plan = goforward.load(ws, plan_id)
        return page(request, "rate_change.html", {"plan": plan})

    @app.post("/rate-changes/{plan_id}/apply", response_class=HTMLResponse)
    def rate_change_apply(
        request: Request, plan_id: str, author: str = Form(""), note: str = Form("")
    ) -> Response:
        try:
            applied = goforward.apply(ws, plan_id, author, note)
        except WorkspaceError as exc:
            plan = goforward.load(ws, plan_id)
            ctx = {"plan": plan, "apply_error": str(exc), "author": author, "note": note}
            return page(request, "rate_change.html", ctx, status_code=400)
        files = [str(p.relative_to(ws.s.root)) for p in applied.files]
        return page(request, "rate_change_done.html", {"plan": applied.plan, "files": files})

    @app.post("/rate-changes/{plan_id}/discard")
    def rate_change_discard(plan_id: str) -> Response:
        plan = goforward.load(ws, plan_id)
        goforward.discard(ws, plan_id)
        return RedirectResponse(f"/products/{plan.product_dir}/rates/change", status_code=303)

    @app.get("/modules", response_class=HTMLResponse)
    def modules(request: Request) -> Response:
        return page(request, "modules.html", {"modules": catalog.modules(), "usage": usage()})

    @app.get("/modules/{name}", response_class=HTMLResponse)
    def module_source(request: Request, name: str) -> Response:
        info = catalog.find(name)
        if info is None:
            raise WorkspaceError(f"No registered module {name}")
        return page(request, "module.html", {"m": info, "usage": usage().get(name, [])})

    return app


def _section(section_id: str) -> schema.Section:
    try:
        return schema.SECTIONS_BY_ID[section_id]
    except KeyError:
        raise WorkspaceError(f"No section {section_id}") from None
