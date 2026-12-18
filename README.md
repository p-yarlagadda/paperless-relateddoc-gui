# Paperless Linker

Visually match bank confirmations to invoices, receipts and purchase orders in **Paperless-ngx**. Pick a confirmation, compare thumbnails and link several documents in one review.

[Quick start](#install) · [Linux desktop shortcut](docs/linux.md) · [Operator guide](docs/guide.md) · [Contributing](CONTRIBUTING.md)

![Two sample bills selected for a bank confirmation](docs/workspace.png)

*Example workspace with synthetic documents.*

## How it works

1. Choose a bank confirmation from the inbox, today's additions or the full archive.
2. Review documents from the same correspondent created within **±1 calendar day**. Widen the range, search by title or override the correspondent when needed.
3. Open PDFs in new tabs. Select bills with checkboxes, Shift-click or drag a group onto the confirmation.
4. Review the IDs and any hidden selections. In write mode, confirm the change. Linker checks the saved links in both directions before reporting success.

Paperless stores the relationships in its native Document Link field. Each selected document links to the confirmation independently. Linker runs locally with Python, FastAPI and vanilla JavaScript. No Docker, Node.js or separate database is required.

> **Dry run is the default.** Browsing and reviewing selections leave the archive unchanged. Read the [write verification guide](docs/guide.md#write-verification) before enabling writes.

## Install

Use Python 3.11 or later. Open a terminal in this folder. On macOS or Linux run

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
```

On Windows use PowerShell

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
```

Edit the private `.env` locally. Set PAPERLESS_URL to the HTTPS root without /api and put your own token in PAPERLESS_API_TOKEN. Start with a read-only account with access to document types, correspondents, tags, custom fields and the intended documents. Leave MODE=dry. Protect the file with your account permissions and keep it out of backups shared with others. Existing environment variables take precedence.

```sh
python main.py
```

Open [Paperless Linker](http://127.0.0.1:8000). Restart after changing settings. The launcher reads HOST and PORT and runs Uvicorn with access logging off. For a direct equivalent use `uvicorn main:app --host 127.0.0.1 --port 8000 --no-access-log`. Use one worker.

## Compatibility and privacy

Tested with **Paperless-ngx 3.2.1 and API 10**. The [verification notes](docs/guide.md#what-was-verified) describe the live checks and limitations. A bank confirmation document type, inbox tag and Document Link field must already exist for the full workflow. Their names are configurable in [the example configuration](.env.example).

The token stays on the Python server. Linker has no separate login. Keep it on loopback and use only on a trusted machine. For private remote access, see [security and troubleshooting](docs/guide.md#security-and-troubleshooting).

This is an independent companion project for [Paperless-ngx](https://github.com/paperless-ngx/paperless-ngx).
