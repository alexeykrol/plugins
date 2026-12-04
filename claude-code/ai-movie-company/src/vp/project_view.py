"""What `vp projects show` tells about one project. Read only, derived from vp.position.

Raw error text and commands of the position stay out: only labels for closed codes are shown.
"""
from __future__ import annotations

import hashlib
from typing import Any

# The codes of position["waiting_for"] in plain words (ru, en). `_PERSON`: the person has to act.
_PERSON = {
    "fragment_review": ("Посмотрите фрагменты и скажите, какие брать",
                        "Look at the fragments and say which to keep"),
    "publish_approval": ("Решите, публиковать ли ролики", "Decide whether to publish the videos"),
    "terms_not_accepted": ("Примите условия", "Accept the terms"),
    "brief_approval": ("Утвердите бриф", "Approve the brief"),
    "sketch_approval": ("Утвердите раскадровку", "Approve the storyboard"),
    "music_choice": ("Выберите музыку или вариант без неё", "Choose music, or go without it"),
    "voice_choice": ("Выберите, как делаем голос", "Choose how the voice is made"),
    # set by Elsa with `vp wait <job> --for <code>` (vp.waiting.CODES)
    "service_connect": ("Подключите сервис, о котором спросила Эльза",
                        "Connect the service Elsa asked about"),
    "person_choice": ("Ответьте на вопрос Эльзы в диалоге", "Answer Elsa's question in the chat"),
    "missing_transcript": ("Решите, как получить расшифровку речи",
                           "Decide how to get the speech transcript"),
}
_OTHER = {
    "judgment": ("Следующий шаг за Эльзой", "The next step is Elsa's"),
    "youtube_quota": ("Ждём, пока обновится лимит YouTube", "Waiting for the YouTube limit to reset"),
    "route_disabled": ("Этот способ обработки выключен", "This kind of processing is turned off"),
    "missing_fragments": ("Нет списка фрагментов", "The fragment list is missing"),
    "item_dependency": ("Сначала закончится работа над другим роликом",
                        "Another video has to finish first"),
    "stale_lock": ("Прошлая работа оборвалась, Эльза это проверит",
                   "The last run stopped midway; Elsa will check it"),
    "unverified_lock": ("Проект занят на другом компьютере", "The project is in use on another computer"),
    "lock_no_progress": ("Проект занят, хода пока не видно", "The project is busy, no progress seen yet"),
    "interrupted_run": ("Прошлая работа оборвалась, Эльза это проверит",
                        "The last run stopped midway; Elsa will check it"),
    "step_failed": ("Шаг завершился с ошибкой, Эльза разберётся", "A step failed; Elsa will look into it"),
}
_PAUSED = ("Работа остановилась, Эльза проверит почему", "Work stopped; Elsa will check why")


def project_id(folder: str) -> str:
    """Stable id for the panel, which names a project by it and never by a path."""
    return hashlib.sha256(folder.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def needs_person(current: dict[str, Any]) -> bool:
    code = (current.get("waiting_for") or {}).get("code")
    return current["state"] == "waiting_person" or code in _PERSON


def status_of(current: dict[str, Any] | None) -> str:
    """work | waiting (for the person) | failed | done | unknown"""
    if current is None or current["state"] == "unknown":
        return "unknown"
    if current["state"] in ("done", "failed"):
        return current["state"]
    return "waiting" if needs_person(current) else "work"


def waiting_of(current: dict[str, Any]) -> dict[str, Any] | None:
    code = (current.get("waiting_for") or {}).get("code")
    if not code:
        return None
    ru, en = _PERSON.get(code) or _OTHER.get(code) or _PAUSED
    return {"code": code, "person": needs_person(current), "text": {"ru": ru, "en": en}}


def finished(current: dict[str, Any]) -> bool:
    """The work is complete: the position is done, or a finished job waits for an answer to a
    question in the dialog (vp.waiting marks it `waiting_for.after = "done"`)."""
    return current["state"] == "done" or (current.get("waiting_for") or {}).get("after") == "done"


def with_status(steps: list[dict[str, Any]], current: dict[str, Any]) -> list[dict[str, Any]]:
    """Give the position's own step its live status; the other steps keep theirs."""
    state = current["state"]
    live = ("done" if finished(current) else "failed" if state == "failed" else
            "waiting" if needs_person(current) else "current")
    return [{**s, "status": live} if s["id"] == current["step"] else s for s in steps]


def progress_of(phases: list[dict[str, Any]]) -> dict[str, int] | None:
    if not phases:
        return None
    return {"done": sum(p["status"] == "done" for p in phases), "total": len(phases)}
