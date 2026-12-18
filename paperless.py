import asyncio
import os
import logging
import hashlib
import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, PositiveInt, StrictInt, TypeAdapter, HttpUrl, SecretStr

load_dotenv(Path(__file__).with_name(".env"))
log = logging.getLogger("linker")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
env = os.getenv


class Problem(Exception):
    def __init__(self, message, code=409, **details):
        self.code = code
        self.body = dict(
            message=message,
            error=f"linker_{code}",
            retryable=code >= 500,
            state_known=True,
            partial=False,
        )
        self.body.update(details)
        log.warning("%s", message)


class Doc(BaseModel):
    id: PositiveInt
    title: str
    correspondent: int | None
    document_type: int | None
    created: date | None
    added: date | None
    links: list[StrictInt]
    revision: str


class Page(BaseModel):
    results: list[Doc]
    more: bool = False


def day(value, zone):
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
        return (dt.astimezone(zone) if dt.tzinfo else dt).date()
    except (ValueError, TypeError):
        return None


def fields(row):
    result = {}
    if not isinstance(row.get("custom_fields"), list):
        raise Problem("Incomplete custom fields. Check API version and permissions.")
    for entry in row["custom_fields"]:
        if (
            not isinstance(entry, dict)
            or type(entry.get("field")) != int
            or "value" not in entry
            or entry["field"] in result
        ):
            raise Problem("Unsupported custom field representation.")
        result[entry["field"]] = entry["value"]
    return result


class Paperless:
    def __init__(self, transport=None):
        url = TypeAdapter(HttpUrl).validate_python(
            env("PAPERLESS_URL", "https://paperless.example.com")
        )
        token = SecretStr(env("PAPERLESS_API_TOKEN", "").strip())
        if (
            url.scheme != "https"
            or url.username
            or url.password
            or url.query
            or url.fragment
        ):
            raise Problem("Set PAPERLESS_URL to the HTTPS site root.")
        if not token.get_secret_value():
            raise Problem("Add PAPERLESS_API_TOKEN to the local .env file and restart.")
        self.zone = ZoneInfo(env("PAPERLESS_TIMEZONE", "Asia/Kolkata"))
        self.days = int(env("DEFAULT_DATE_RANGE_DAYS", "1"))
        self.mode = env("MODE", "dry")
        self.test_ids = {int(i) for i in env("TEST_IDS", "").split(",") if i.strip()}
        limit = int(env("MAX_CONCURRENT_REQUESTS", "5"))
        timeout = float(env("REQUEST_TIMEOUT_SECONDS", "30"))
        if (
            limit < 1
            or timeout <= 0
            or not 0 <= self.days <= 3652058
            or self.mode not in ("dry", "test", "live")
        ):
            raise Problem("Invalid timeout, concurrency, date range or mode.")
        self.sem = asyncio.Semaphore(limit)
        self.lock = asyncio.Lock()
        self.client = httpx.AsyncClient(
            base_url=str(url).rstrip("/") + "/api/",
            headers={
                "Authorization": "Token " + token.get_secret_value(),
                "Accept": "application/json; version=10",
            },
            timeout=timeout,
            transport=transport,
        )
        self.version = ""
        self.api_version = ""
        self.ready = False

    async def request(self, path, method="GET", **kwargs):
        try:
            async with self.sem:
                r = await self.client.request(method, path, **kwargs)
        except httpx.TimeoutException:
            raise Problem("Paperless timed out.", 504)
        except httpx.HTTPError:
            raise Problem("Cannot reach Paperless. Check URL and TLS.", 502)
        if not r.is_success:
            raise Problem(
                {
                    401: "Check your Paperless token.",
                    403: "Insufficient Paperless permissions.",
                    404: "Document or endpoint unavailable.",
                    406: "Server does not support API version 10.",
                    400: "Paperless rejected the filters or update.",
                }.get(r.status_code, "Paperless request failed."),
                r.status_code if r.status_code >= 400 else 502,
            )
        api_version = r.headers.get("x-api-version")
        if api_version:
            self.api_version = api_version
        version = r.headers.get("x-version")
        if version:
            if self.version and version != self.version:
                raise Problem("Paperless version changed. Restart and revalidate.")
            self.version = version
        return r

    async def get(self, path, **params):
        r = await self.request(path + "/", params=params)
        try:
            data = r.json()
            if not isinstance(data, dict):
                raise ValueError
            return data
        except ValueError:
            raise Problem(
                "Expected Paperless JSON. Check the site URL and login proxy.", 502
            )

    async def page(self, path, page, **params):
        data = await self.get(path, page=page, page_size=60, **params)
        if not isinstance(data.get("results"), list) or "next" not in data:
            raise Problem("Unexpected pagination format.", 502)
        return data["results"], bool(data["next"])

    async def collect(self, path, **params):
        rows = {}
        page = 1
        while True:
            batch, more = await self.page(path, page, **params)
            before = len(rows)
            rows.update({r["id"]: r for r in batch})
            if not more:
                return list(rows.values())
            if len(rows) == before:
                raise Problem("Paperless pagination stalled.", 502)
            page += 1

    async def discover(self):
        self.ready = False
        types, people, tags, defs = await asyncio.gather(
            *(
                self.collect(k)
                for k in ("document_types", "correspondents", "tags", "custom_fields")
            )
        )

        def resolve(items, key, default):
            explicit = env(key + "_ID")
            name = env(key, default)
            matches = [
                x
                for x in items
                if (
                    x["id"] == int(explicit)
                    if explicit
                    else x["name"].casefold() == name.casefold()
                )
            ]
            if len(matches) != 1:
                raise Problem(
                    f"Missing or ambiguous {key}. Check its name or set {key}_ID."
                )
            return matches[0]

        bank = resolve(types, "BANK_CONFIRMATION_DOCUMENT_TYPE", "Bank Confirmation")
        field = resolve(defs, "DOCUMENT_LINK_FIELD", "Related Documents")
        if field["data_type"] != "documentlink":
            raise Problem("DOCUMENT_LINK_FIELD must be a Document Link field.")
        self.bank = bank["id"]
        self.field = field["id"]
        self.link_fields = {f["id"] for f in defs if f["data_type"] == "documentlink"}
        self.field_ids = {f["id"] for f in defs}
        self.inbox = [t["id"] for t in tags if t.get("is_inbox_tag")]
        self.names = {
            k: {v["id"]: v["name"] for v in items}
            for k, items in [("people", people), ("types", types)]
        }
        self.ready = True
        log.info("Metadata validated. Paperless %s", self.version or "unknown")

    def doc(self, row):

        links = fields(row).get(self.field)
        if links is None:
            links = []
        if not isinstance(links, list) or any(type(i) != int or i <= 0 for i in links):
            raise Problem("Unexpected Document Link value.")
        revision = hashlib.sha256(
            json.dumps(
                [self.field, self.bank]
                + [
                    row.get(k)
                    for k in (
                        "modified",
                        "correspondent",
                        "document_type",
                        "created",
                        "title",
                        "custom_fields",
                    )
                ],
                sort_keys=True,
            ).encode()
        ).hexdigest()
        return Doc(
            id=row["id"],
            title=row.get("title") or f"Document #{row['id']}",
            correspondent=row.get("correspondent"),
            document_type=row.get("document_type"),
            created=day(row.get("created"), self.zone),
            added=day(row.get("added"), self.zone),
            links=sorted(set(links)),
            revision=revision,
        )

    projection = (
        "id,title,correspondent,document_type,created,added,modified,custom_fields,tags"
    )

    async def raw(self, i):
        row = await self.get(f"documents/{i}", fields=self.projection)
        if row.get("id") != i:
            raise Problem("Unexpected document ID.")
        return row

    async def many(self, ids):
        ids = sorted(set(ids))
        result = {}
        for n in range(0, len(ids), 60):
            batch = ids[n : n + 60]
            rows = await self.collect(
                "documents", id__in=",".join(map(str, batch)), fields=self.projection
            )
            if {r["id"] for r in rows} != set(batch):
                raise Problem(
                    "A document is missing or inaccessible. Refresh before continuing."
                )
            result.update({r["id"]: r for r in rows})
        return result

    async def banks(self, scope, page):
        params = {
            "document_type__id": self.bank,
            "fields": self.projection,
            "ordering": "-added",
        }
        today = datetime.now(self.zone).date()
        if scope == "inbox":
            if not self.inbox:
                raise Problem(
                    "No inbox tags configured. Choose All bank confirmations."
                )
            params["tags__id__in"] = ",".join(map(str, self.inbox))
        if scope == "today":
            start = datetime.combine(today, datetime.min.time(), self.zone)
            params.update(
                added__gte=start.isoformat(),
                added__lt=(start + timedelta(days=1)).isoformat(),
            )
        rows, more = await self.page("documents", page, **params)
        return Page(
            results=[
                d
                for r in rows
                if (d := self.doc(r)).document_type == self.bank
                and (scope != "today" or d.added == today)
                and (
                    scope != "inbox" or set(self.inbox).intersection(r.get("tags", []))
                )
            ],
            more=more,
        )

    async def candidates(self, target, span, start, end, person, title, kind):
        params = {"fields": self.projection}
        if person is None:
            person = target.correspondent
        if not person and not title.strip():
            raise Problem("Choose a correspondent or enter a title.", 422)
        if person:
            params["correspondent__id"] = person
        if title.strip():
            params["title__icontains"] = title.strip()
        if kind:
            params["document_type__id"] = kind
        if span == "all":
            start = end = None
        elif span != "custom":
            if not target.created:
                raise Problem("Choose custom dates or All dates.", 422)
            try:
                delta = timedelta(days=int(span))
                start, end = target.created - delta, target.created + delta
            except (ValueError, OverflowError):
                raise Problem("Invalid day range.", 422)
        if span != "all":
            if not start or not end or start > end:
                raise Problem("Choose a valid start and end date.", 422)
            params.update(created__gte=start.isoformat(), created__lte=end.isoformat())
        rows = await self.collect("documents", **params)
        excluded = {target.id, *target.links}
        docs = [
            d
            for r in rows
            if (d := self.doc(r)).id not in excluded
            and (not person or d.correspondent == person)
            and (not kind or d.document_type == kind)
            and (not start or d.created and start <= d.created <= end)
            and title.strip().casefold() in d.title.casefold()
        ]
        return sorted(
            docs,
            key=lambda d: (
                abs((d.created - target.created).days)
                if target.created and d.created
                else 9999999,
                d.created or date.max,
                d.id,
            ),
        )
