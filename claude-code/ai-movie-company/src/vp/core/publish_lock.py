"""Keep real YouTube access off during the alpha rehearsal."""
from __future__ import annotations

import os

from .errors import VPError


class PublishLockedRehearsal(VPError):
    code = "publish_locked_rehearsal"

    def __init__(self) -> None:
        super().__init__(
            "data",
            "В альфе загрузка и публикация на YouTube выключены: работаем в режиме репетиции."
            " / Uploading and publishing to YouTube are off in the alpha: we work in rehearsal mode.",
            code=self.code,
        )

    def __str__(self) -> str:
        return f"[{self.kind}] {self.code}: {self.msg}"


def require_publish_unlocked() -> None:
    if os.environ.get("VP_ALLOW_PUBLISH") != "1":
        raise PublishLockedRehearsal()
