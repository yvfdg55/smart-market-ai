"""Local mail sink.

Outgoing mail (verification and password-reset links) is written as .eml
files to a local directory so the deployment stays offline; a mail worker
or an operator tool can drain this directory into a real SMTP relay later.
The API never returns tokens in responses and never logs them.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import get_settings

logger = logging.getLogger("smart_market.mail")


async def send_local_mail(*, to_email: str, subject: str, body: str) -> Path | None:
    settings = get_settings()
    directory = Path(settings.mail_dir)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        path = directory / f"{stamp}-{uuid.uuid4().hex[:10]}.eml"
        content = (
            f"To: {to_email}\n"
            f"Subject: {subject}\n"
            f"Date: {datetime.now(UTC).isoformat()}\n\n"
            f"{body.rstrip()}\n"
        )
        path.write_text(content, encoding="utf-8")
        return path
    except OSError:
        # Mail delivery must never lose a registration or reset request;
        # the user can ask for a new link once the directory is writable.
        logger.warning("local mail sink is not writable; message for %s was not stored", to_email)
        return None
