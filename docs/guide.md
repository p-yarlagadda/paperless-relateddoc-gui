# Operator guide

[Quick start](../README.md) · [Linux shortcut](linux.md) · [Write verification](#write-verification)

## Configure and use

- Check BANK_CONFIRMATION_DOCUMENT_TYPE and DOCUMENT_LINK_FIELD against the names in Paperless. Matching ignores case. Use the corresponding optional numeric _ID setting to disambiguate. Nothing is created automatically. The refresh icon reloads cached reference data. After connecting, /api/config shows resolved bank, field and inbox IDs, names and version without the token.
- Full inbox uses any tag marked is_inbox_tag. Added today uses added across the archive in PAPERLESS_TIMEZONE. All bank confirmations ignores tags. Load more pages or search the sidebar by title or correspondent.
- Choose a confirmation. The pinned card shows the target. Existing links stay separate. Matching uses the exact correspondent and created date within DEFAULT_DATE_RANGE_DAYS on either side, inclusive. Change the range, search titles or choose a different correspondent from the text field. Choose Any correspondent with a title for a broader search. Clear the override to return to the target correspondent.
- Click cards or checkboxes, Shift-click a range, or use Space on a focused checkbox. The eye opens the native PDF viewer in another tab. Selections survive filters. Review includes hidden selections and flags different correspondents. Drag one card or a selected group to the pinned confirmation for the same review. Dry run lists existing, requested and proposed IDs without changing Paperless.
- With writes enabled, confirm the review to save. Undo reviews only the IDs just added. Remove link changes the relationship only. Refresh after conflicts. If verification fails, inspect both sides before trying again. A timeout can mean the change already happened.

## Write verification

| Mode | What the server permits |
| --- | --- |
| `dry` (default) | Read documents and preview proposed IDs. Confirmation cannot write. |
| `test` | Change links only when the target, requested IDs and all existing target links are in `TEST_IDS`. |
| `live` | Change reviewed links on accessible bank confirmations. The version guard still applies. |

1. Stay in dry mode. Check X-Version and X-Api-Version on an authenticated Paperless response against your administrator's installed release. Confirm the resolved IDs, inbox and today sets, date boundaries, previews, thumbnail visibility, and existing IDs against Paperless. Inspect a known linked document's custom_fields array in the authenticated API. Confirm field is the numeric ID and value contains the expected integer IDs.
2. Before any change, verify the deployed implementation supports the payloads below and automatic reverse updates. Use only approved disposable documents without other relationships or workflow consequences. Record all initial fields and links. Provide a least-privilege token with appropriate edit access. Set MODE=test, TEST_IDS to the comma-separated disposable IDs including the target, and VERIFIED_VERSION to the exact X-Version value. Restart. The write path requires X-Api-Version 10 and matching X-Version. Missing headers block writes.
3. Confirm one test link, inspect both sides and every unrelated field, then append several more. Check no candidate-to-candidate links were added. Remove one, verify both sides and the remaining links, then restore the disposable set through separately reviewed removals. Check other metadata and workflow effects in Paperless. Stop on any discrepancy.
4. Only after successful checks and explicit approval, MODE=live removes the disposable ID restriction. Restart. Revert to dry mode before upgrades or changing the instance. Never use real documents for automated tests.

Additions use POST documents/bulk_edit/ with modify_custom_fields and only the configured field on the target. Bulk editing can replace the old list before reverse removals are computed. Removals therefore PATCH only custom_fields on the target, replaying every fresh field/value pair. The upstream serializer computes reverse changes before replacement. Unknown field definitions and additional populated Document Link fields block removal. Ensure the account sees all fields and can round-trip their values. There is no fallback write on incompatible servers.

Linker serializes local changes, compares document revisions, rereads the target immediately before writing and checks target links, requested reverse links and unrelated field values afterwards. It never automatically retries a write. There is no guaranteed atomic compare-and-swap across clients. Avoid simultaneous external edits. Paperless workflows can still run on changes. Post-write detection cannot undo an external race.

### What was verified

On one Paperless-ngx 3.2.1 installation with API 10, the operator approved a controlled test with one confirmation and two bills. Linker added the first bill, appended the second, removed the second and added it again. After each operation the target and both reverse link sets matched expectations. Unrelated custom fields and the compared title, correspondent, type, tags, creation and added dates stayed unchanged. Modification timestamps may change. These observations do not guarantee behaviour on other installations.

See the 3.2.1 [API guide](https://github.com/paperless-ngx/paperless-ngx/blob/v3.2.1/docs/api.md), [serializer](https://github.com/paperless-ngx/paperless-ngx/blob/v3.2.1/src/documents/serialisers.py) and [bulk editor](https://github.com/paperless-ngx/paperless-ngx/blob/v3.2.1/src/documents/bulk_edit.py).

## Security and troubleshooting

This application has **no login**. Anyone who can reach it with an allowed host can use the configured account. Keep the loopback default. For phone access, put an authenticated HTTPS reverse proxy on a protected private network or VPN in front of loopback. Allow only the proxy hostname in ALLOWED_HOSTS alongside localhost as needed. Restrict direct access with a firewall. Never forward the app port to the public internet. Keep TLS verification enabled and avoid logging upstream headers, query strings or response bodies.

- A disconnected status usually indicates a missing token, incorrect HTTPS root, missing permissions, incompatible API or a proxy login page. Check names and IDs, then restart. No inbox tags means use All bank confirmations or configure Paperless separately.
- Missing dates require explicit custom dates or All dates. Missing correspondents require manual selection or title search. A missing linked document can prevent loading the linked section. Check access in Paperless.
- Thumbnails use private five-minute browser caching. Retry failed images on the card. Only PDF previews are served inline. The browser must allow its native viewer. Individual previews are buffered in memory. Very broad searches collect matching metadata across pages for global sorting. Narrow by date or correspondent on large archives. REQUEST_TIMEOUT_SECONDS and MAX_CONCURRENT_REQUESTS govern upstream requests.
