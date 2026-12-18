# Run Paperless Linker from the Linux desktop

The shortcut starts a local server on demand and opens the workspace in your default browser. Clicking again reuses the running service. Closing the browser leaves the server available until you stop it or end the user session. Installation does not enable automatic startup at login.

## Install once

Complete the [Python setup](../README.md#install) first. Use a Linux desktop with systemd user services and xdg-open. Stop any manually started copy with Ctrl+C in its terminal. From the project root run the following command as your normal user.

```sh
.venv/bin/python desktop.py --install
```

Search for **Paperless Linker** in Applications. A shortcut also appears in your Desktop directory if one exists. GNOME may require right-clicking the icon and choosing **Allow Launching**. If desktop icons are hidden, launch from Applications and pin it to the dock.

The installer writes a user service and desktop entries. Only paths to the launcher, Python interpreter and icon are embedded. The service reads the project’s private `.env` at startup. Keep HOST at 127.0.0.1. If you move the project, recreate its virtual environment and run the installer again.

## Manage the server

Right-click the app in the launcher and choose **Stop Paperless Linker** where supported. These commands work from a terminal.

```sh
systemctl --user status paperless-linker
systemctl --user restart paperless-linker
systemctl --user stop paperless-linker
```

Restart after changing the configuration. If the browser does not open, check the service status, confirm the configured port is free and check that xdg-open has a default browser. Use `journalctl --user -u paperless-linker -n 30` for local diagnostics. Logs can contain document IDs. Keep them private.

## Remove the shortcut

```sh
.venv/bin/python desktop.py --uninstall
```

This stops the managed service and removes its launcher files. Your project, private configuration and Paperless documents remain in place.
