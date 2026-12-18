# Contributing

Use Python 3.11+ in a virtual environment. Run tests from the project root. Keep test credentials and fixtures synthetic. Never submit an archive export, a real document screenshot, tokens or a local configuration file.

## Source and tests

- main.py serves the local API, static files and media.
- paperless.py handles settings, metadata discovery, pagination and matching.
- relationships.py validates and verifies changes.
- static/ contains index.html, app.js and style.css.
- tests/test_linker.py exercises HTTPX MockTransport, FastAPI and Chromium. Test documents and credentials are synthetic.

```sh
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest -q
```

The browser test prefers an installed chromium executable when available. Playwright is development-only.

- desktop.py installs the optional Linux shortcut and manages startup through systemd.
- tests/test_desktop.py checks generated files without modifying the user account.

Keep the browser free of API tokens and upstream custom field values. Changes to writes should cover stale revisions, permissions, timeout recovery, partial updates and reverse relationships. Automated tests must never write to a real Paperless server. Describe your change and the tests you ran in the pull request.
