from typing import Literal, Annotated
from pydantic import BaseModel, Field, StrictInt
from paperless import Problem, fields, log, env

ID = Annotated[StrictInt, Field(gt=0)]


class Change(BaseModel, extra="forbid"):
    target: ID
    ids: list[ID] = Field(min_length=1)
    action: Literal["link", "unlink"]
    revision: str
    candidates: dict[int, str]
    confirm: bool = False


class Result(BaseModel):
    target: int
    existing: list[int]
    requested: list[int]
    final: list[int]
    changed: list[int]
    cross: list[int]
    verified: bool = False


def others(row, key):
    return {k: v for k, v in fields(row).items() if k != key}


async def change(p, c):
    async with p.lock:
        if not p.ready:
            raise Problem("Refresh the connection.")
        ids = set(c.ids)
        if c.target in ids:
            raise Problem("A document cannot link to itself.", 422)
        before = await p.many(ids)
        docs = {i: p.doc(r) for i, r in before.items()}
        raw = await p.raw(c.target)
        target = p.doc(raw)
        if (
            target.document_type != p.bank
            or target.revision != c.revision
            or any(c.candidates.get(i) != d.revision for i, d in docs.items())
        ):
            raise Problem("Documents changed. Refresh and review the selection.")
        old = set(target.links)
        if c.target in old or any(
            (i in old) != (c.target in d.links) for i, d in docs.items()
        ):
            raise Problem(
                "Inconsistent existing links. Inspect both sides in Paperless."
            )
        final = old | ids if c.action == "link" else old - ids
        result = Result(
            target=c.target,
            existing=sorted(old),
            requested=sorted(ids),
            final=sorted(final),
            changed=sorted(final ^ old),
            cross=sorted(
                i for i, d in docs.items() if d.correspondent != target.correspondent
            ),
        )
        if not c.confirm or p.mode == "dry":
            return result
        if (
            p.api_version != "10"
            or not p.version
            or p.version != env("VERIFIED_VERSION")
        ):
            raise Problem("Verify the Paperless version before enabling changes.")
        if p.mode == "test" and not ({c.target} | ids | old) <= p.test_ids:
            raise Problem("Only disposable test IDs are enabled.")
        if c.action == "unlink":
            values = fields(raw)
            if not set(values) <= p.field_ids or any(
                values.get(k) for k in p.link_fields - {p.field}
            ):
                raise Problem(
                    "Cannot safely replay unknown fields or a second populated Document Link field. Remove this link in Paperless."
                )
        log.info(
            "%s target=%d requested=%s changes=%s",
            c.action,
            c.target,
            result.requested,
            result.changed,
        )
        if not result.changed:
            result.verified = True
            return result
        if c.action == "link":
            path, method, body = (
                "documents/bulk_edit/",
                "POST",
                dict(
                    documents=[c.target],
                    method="modify_custom_fields",
                    parameters=dict(
                        add_custom_fields={str(p.field): result.final},
                        remove_custom_fields=[],
                    ),
                ),
            )
        else:
            # Bulk edit can replace the old list before computing reverse removals.
            payload = [
                dict(field=k, value=result.final if k == p.field else v)
                for k, v in fields(raw).items()
            ]
            path, method, body = (
                f"documents/{c.target}/",
                "PATCH",
                {"custom_fields": payload},
            )
        if p.doc(await p.raw(c.target)).revision != c.revision:
            raise Problem("Target changed. Refresh before writing.")
        failure = None
        try:
            await p.request(path, method, json=body)
        except Problem as exc:
            failure = exc
        try:
            updated = await p.raw(c.target)
            actual = set(p.doc(updated).links)
            after = await p.many(ids)
            reverse = {i: set(p.doc(r).links) for i, r in after.items()}
            intact = others(updated, p.field) == others(raw, p.field) and all(
                others(after[i], p.field) == others(before[i], p.field) for i in ids
            )
            correct = all(
                reverse[i]
                == ((set(d.links) - {c.target}) | ({c.target} if i in final else set()))
                for i, d in docs.items()
            )
        except Exception:
            raise Problem(
                "Update status unknown. Refresh and inspect both sides before retrying.",
                502,
                state_known=False,
                partial=None,
                retryable=False,
                target=c.target,
                ids=result.requested,
            )
        result.verified = actual == final and intact and correct
        log.info("target=%d verified=%s", c.target, result.verified)
        if not result.verified:
            partial = (
                actual != old
                or not intact
                or any(reverse[i] != set(d.links) for i, d in docs.items())
            )
            raise Problem(
                (
                    "Partial change or conflict. Inspect both sides in Paperless."
                    if partial
                    else (
                        failure.body["message"]
                        if failure
                        else "Update did not take effect."
                    )
                )
                + " Refresh before retrying.",
                partial=partial,
                target=c.target,
                ids=result.requested,
                current=sorted(actual),
            )
        return result
