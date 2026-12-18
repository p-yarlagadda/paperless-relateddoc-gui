import json
from datetime import date, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

import main
from paperless import Paperless, day


def row(i, links=None, created="2026-12-18", person=2):
    return dict(
        id=i,
        document_type=7 if i in (1, 30) else 8,
        correspondent=person,
        title=f"Document {i}",
        created=created,
        added="2026-11-02T18:35:00Z",
        tags=[6] if i == 1 else [],
        modified="a",
        custom_fields=[
            dict(field=3, value="untouched"),
            dict(field=4, value=links or []),
        ],
    )


class Server:
    def __init__(self):
        self.rows = {i: row(i) for i in range(1, 32)}
        self.rows.update(
            {
                1: row(1, [31]),
                31: row(31, [1], "2024-01-01"),
                2: row(2, [30], "2026-12-17"),
                30: row(30, [2], "2026-12-21"),
                3: row(3, created="2026-12-19"),
                4: row(4, created="2026-12-20"),
                5: row(5, person=9),
                6: row(6, created=None),
            }
        )
        self.writes = []
        self.failure = None

    def __call__(self, r):
        assert r.headers["authorization"] == "Token mock"
        path = r.url.path.removeprefix("/api/").strip("/")
        params = r.url.params

        def ok(data):
            return httpx.Response(
                200,
                json=data,
                headers={"X-Version": "mock-version", "X-Api-Version": "10"},
            )

        if r.method != "GET":
            data = json.loads(r.content)
            self.writes.append(data)
            if self.failure == "denied":
                return httpx.Response(403)
            if r.method == "POST":
                assert (
                    path == "documents/bulk_edit"
                    and data["method"] == "modify_custom_fields"
                )
                (i,) = data["documents"]
                new = data["parameters"]["add_custom_fields"]["4"]
            else:
                i = int(path.split("/")[1])
                assert data["custom_fields"][0] == self.rows[i]["custom_fields"][0]
                new = data["custom_fields"][1]["value"]
            links = self.rows[i]["custom_fields"][1]
            if self.failure != "partial":
                for j in set(new) ^ set(links["value"]):
                    back = self.rows[j]["custom_fields"][1]["value"]
                    if j in new:
                        back.append(i)
                    else:
                        back.remove(i)
            links["value"] = new
            if self.failure == "timeout":
                raise httpx.ReadTimeout("late")
            return ok("OK")
        if path.endswith("preview"):
            return httpx.Response(200, content=b"%PDF-1.5")
        if path.startswith("documents/"):
            return ok(self.rows[int(path.split("/")[1])])
        if path == "documents":
            rows = list(self.rows.values())
            if "id__in" in params:
                rows = [
                    self.rows[int(i)]
                    for i in params["id__in"].split(",")
                    if int(i) in self.rows
                ]
            if "document_type__id" in params:
                rows = [r for r in rows if r["document_type"] == 7]
            if "id__in" not in params and len(rows) > 10:
                return ok(
                    dict(
                        results=rows[:10] if params["page"] == "1" else rows[10:],
                        next="https://invalid.example"
                        if params["page"] == "1"
                        else None,
                    )
                )
        else:
            rows = {
                "document_types": [
                    dict(id=7, name="Bank Confirmation"),
                    dict(id=8, name="Bill"),
                ],
                "tags": [dict(id=6, is_inbox_tag=True)],
                "correspondents": [dict(id=2, name="Example supplier")],
                "custom_fields": [
                    dict(id=3, name="Note", data_type="string"),
                    dict(id=4, name="Related Documents", data_type="documentlink"),
                ],
            }[path]
        return ok(dict(results=rows, next=None))


@pytest.fixture
def setup(monkeypatch):
    s = Server()
    for k, v in dict(
        PAPERLESS_API_TOKEN="mock",
        PAPERLESS_URL="https://mock.invalid",
        PAPERLESS_TIMEZONE="Asia/Kolkata",
        BANK_CONFIRMATION_DOCUMENT_TYPE_ID="7",
        DOCUMENT_LINK_FIELD_ID="4",
        MODE="live",
        VERIFIED_VERSION="mock-version",
        TEST_IDS="",
    ).items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(main, "Paperless", lambda: Paperless(httpx.MockTransport(s)))
    with TestClient(
        main.app, base_url="http://localhost", headers={"X-Linker": "1"}
    ) as client:
        yield client, s


def body(client, ids, target=1, action="link"):
    def rev(i):
        return client.get(f"/api/documents/{i}").json()["revision"]

    return dict(
        target=target,
        revision=rev(target),
        candidates={i: rev(i) for i in ids},
        ids=ids,
        action=action,
        confirm=True,
    )


def send(c, data):
    return c.post("/api/relationships", json=data)


@pytest.mark.parametrize("n", [1, 2, 10, 23])
def test_append_and_undo(setup, n):
    c, s = setup
    ids = list(range(2, 2 + n))
    r = send(c, body(c, ids + [2, 31])).json()
    assert r["verified"] and r["changed"] == ids and r["final"] == ids + [31]
    assert send(c, body(c, ids)).json()["changed"] == []
    assert len(s.writes) == 1
    assert c.get("/api/documents/2").json()["links"] == [1, 30]
    assert send(c, body(c, r["changed"], action="unlink")).json()["final"] == [31]
    assert c.get("/api/documents/2").json()["links"] == [30]
    assert all(r["custom_fields"][0]["value"] == "untouched" for r in s.rows.values())


@pytest.mark.parametrize(
    "failure,status", [("timeout", 200), ("partial", 409), ("denied", 409)]
)
def test_verification(setup, failure, status):
    c, s = setup
    s.failure = failure
    r = send(c, body(c, [2, 3]))
    assert r.status_code == status and len(s.writes) == 1
    if status == 409:
        assert r.json()["partial"] == (failure == "partial")
    else:
        assert r.json()["verified"]


def test_guards(setup):
    c, s = setup
    assert send(c, body(c, [1])).status_code == 422
    data = body(c, [5])
    data["confirm"] = False
    assert send(c, data).json()["cross"] == [5]
    data["confirm"] = True
    main.app.state.p.mode = "dry"
    assert not send(c, data).json()["verified"]
    main.app.state.p.mode = "test"
    assert send(c, data).status_code == 409
    s.rows[1]["modified"] = "new"
    assert send(c, data).status_code == 409
    assert (
        c.post(
            "/api/relationships", json=data, headers={"sec-fetch-site": "cross-site"}
        ).status_code
        == 403
    )
    assert not s.writes


def test_matching(setup):
    c, s = setup

    def match(q=""):
        r = c.get("/api/documents/1/candidates" + q)
        assert r.status_code == 200, r.text
        return [x["id"] for x in r.json()]

    assert match() == list(range(7, 30)) + [2, 3]
    assert match("?span=0") == list(range(7, 30))
    assert match("?span=custom&start=2026-12-19&end=2026-12-20") == [3, 4]
    assert match("?span=all")[-3:] == [4, 30, 6]
    assert match("?person=9") == [5]
    assert c.get("/api/documents/1/links").json()[0]["id"] == 31
    assert c.get("/api/banks").json()["results"][0]["id"] == 1
    assert len(c.get("/api/banks?scope=all").json()["results"]) == 2
    assert c.get("/api/documents/1/candidates?span=custom").status_code == 422
    s.rows[1]["correspondent"] = None
    assert c.get("/api/documents/1/candidates").status_code == 422
    s.rows[1]["created"] = None
    assert c.get("/api/documents/1/candidates?person=2").status_code == 422
    assert match("?span=all&person=2")
    assert day("2026-12-17T20:00:00Z", main.app.state.p.zone) == date(2026, 12, 18)
    s.rows[30]["added"] = datetime.now(main.app.state.p.zone).isoformat()
    assert 30 in [x["id"] for x in c.get("/api/banks?scope=today").json()["results"]]
    assert (
        c.get("/api/documents/2/preview")
        .headers["content-disposition"]
        .startswith("inline")
    )


def test_browser(setup):
    import shutil
    from playwright.sync_api import sync_playwright, expect

    c, s = setup

    def route(handler):
        req = handler.request
        if "/thumb?v=" in req.url:
            import base64

            return handler.fulfill(
                content_type="image/png",
                body=base64.b64decode(
                    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
                ),
            )
        if req.url.endswith("/thumb"):
            return handler.fulfill(status=404)
        r = c.request(
            req.method,
            req.url,
            content=req.post_data,
            headers={"content-type": "application/json"},
        )
        handler.fulfill(
            status=r.status_code,
            body=r.content,
            content_type=r.headers.get("content-type", "text/plain"),
        )

    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=shutil.which("chromium"))
        ctx = b.new_context(viewport={"width": 1300, "height": 880})
        ctx.route("http://localhost/**", route)
        p = ctx.new_page()
        p.set_default_timeout(12000)
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.goto("http://localhost/")
        p.locator(".pick").first.press("Enter")
        expect(p.locator("#grid article")).to_have_count(25)
        expect(p.locator("#grid .thumb button").first).to_be_visible()
        p.locator("#grid .thumb button").first.click()
        p.wait_for_function("document.querySelector('#grid img')?.naturalWidth === 1")
        p.locator("#grid input").first.press("Space")
        expect(p.locator("#count")).to_have_text("1 selected")
        with ctx.expect_page(timeout=4000) as pop:
            p.locator("#grid .eye").first.click()
        assert "/preview" in pop.value.url
        pop.value.close()
        p.bring_to_front()
        p.locator("#grid article .info").nth(2).click(modifiers=["Shift"])
        expect(p.locator("#count")).to_have_text("3 selected")
        p.select_option("#size", "compact")
        p.click("#select")
        p.select_option("#span", "0")
        expect(p.locator("#count")).to_have_text("25 selected · 2 hidden")
        p.click("#submit")
        expect(p.locator("#review")).to_contain_text("2 hidden")
        p.click("#cancel")
        p.click("#clear")
        p.locator("#grid article .info").first.drag_to(
            p.locator("#pin article"), force=True
        )
        expect(p.locator("#review")).to_contain_text("Requested IDs")
        p.click("#confirm")
        expect(p.locator("#notice")).to_contain_text("Verified")
        p.click("#notice button")
        p.click("#confirm")
        expect(p.locator("#notice")).to_contain_text("removed")
        p.set_viewport_size({"width": 390, "height": 844})
        p.click("#drawer")
        p.select_option("#scope", "all")
        p.locator(".pick").nth(1).click()
        expect(p.locator("#pin")).to_contain_text("Document 30")
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
        assert len(s.writes) == 2 and not errors
        b.close()


def test_version_and_missing_document(setup, monkeypatch):
    c, s = setup
    monkeypatch.setenv("VERIFIED_VERSION", "unverified")
    data = body(c, [2])
    assert send(c, data).status_code == 409
    del s.rows[2]
    assert send(c, data).status_code == 409
    assert not s.writes


def test_missing_token(monkeypatch):
    monkeypatch.setenv("PAPERLESS_API_TOKEN", "")
    with TestClient(main.app, base_url="http://localhost") as c:
        assert "PAPERLESS_API_TOKEN" in c.get("/api/config").json()["message"]
        assert c.get("/").status_code == 200
