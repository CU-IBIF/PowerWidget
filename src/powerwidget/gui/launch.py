"""Start the web interface on this computer only (UI-01, NFR-11).

The server listens on ``127.0.0.1``, Streamlit's usage statistics are off,
and no page loads anything from the internet, so no data leaves the machine.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ADDRESS = "127.0.0.1"


def streamlit_args(port: int, *, open_browser: bool = True) -> list[str]:
    """Streamlit command-line options for a local-only server."""
    return [
        f"--server.address={ADDRESS}",
        f"--server.port={port}",
        f"--server.headless={'false' if open_browser else 'true'}",
        "--server.fileWatcherType=none",
        "--server.enableCORS=true",
        "--server.enableXsrfProtection=true",
        "--browser.gatherUsageStats=false",
        f"--browser.serverAddress={ADDRESS}",
        "--global.developmentMode=false",
        "--client.toolbarMode=minimal",
        "--theme.base=light",
    ]


def launch(config: Path, port: int = 8501, *, open_browser: bool = True) -> int:
    """Run the app until the user stops it (Ctrl+C)."""
    from streamlit.web import cli as stcli

    os.environ["POWERWIDGET_CONFIG"] = str(config.resolve())
    script = Path(__file__).with_name("streamlit_app.py")
    sys.argv = ["streamlit", "run", str(script), *streamlit_args(port, open_browser=open_browser)]
    try:
        stcli.main()
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0  # pragma: no cover
