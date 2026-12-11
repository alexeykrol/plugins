"""YouTubePublisher — the Publisher interface on YouTube Data API v3 (BUILD §6, SPEC S8–S10).

Google client libraries are imported lazily (only when this adapter is used).

Credentials: an Elsa sign-in or authorized-user JSON token at `youtube.token_path` (refreshed when
expired; the refreshed token is written back atomically with mode 0600). Contents of token and
client-secrets files are never logged, printed or put into errors. There is no interactive
login at runtime: a missing/invalid token is an `auth` error. One-time setup (owner, terminal):
    python -m vp.adapters.youtube authorize            (browser login, writes token_path)
    python -m vp.adapters.youtube convert-token <legacy.pickle>   (Legacy pickle -> JSON token)
    vp youtube disconnect   revoke the login at Google (oauth2.googleapis.com/revoke), delete the
                            token file and the remembered connection state; never prints the token

Uploads: our own resumable protocol on the authorized HTTP object, so that opening the session
(start_upload -> session_uri, saved by S8 BEFORE any byte is sent) and sending bytes
(resume_upload) are separate steps:
  start   POST upload URL (X-Upload-Content-*) -> Location = session_uri
  status  PUT session_uri, Content-Range: bytes */<size|*>
          308 (+Range) incomplete | 200/201 complete (video id) | 404/410 invalid
  chunks  PUT session_uri, Content-Range: bytes a-b/size; a failure (exception or 5xx) while the
          FINAL chunk is in flight raises UploadOutcomeUnknown (the server may have the video).

Every snippet/status change is read-modify-write (videos.update deletes fields not passed);
after a snippet update the vp-… tags are verified. Errors: PublisherError(auth|transport|data);
quota exhaustion = non-retryable transport (QuotaExceeded).

Config (youtube.*): token_path, client_secrets_path, channel_id, chunk_size_mb (8),
uploads_scan_pages (4), playlist_scan_pages (10), timeout_s (300).
"""
from __future__ import annotations

import json
import os
import re
import stat
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from ..core import progress
from ..core.io import atomic_write, parse_iso
from . import youtube_signin as signin
from .publisher import (API_COSTS, UPLOAD_API_CALLS, thumbnail_mimetype, Publisher, PublisherError, UploadOutcomeUnknown,
                        SNIPPET_FIELDS)

SCOPES = signin.SCOPES
SNIPPET_WRITABLE = SNIPPET_FIELDS + ("defaultAudioLanguage",)
STATUS_WRITABLE = ("privacyStatus", "embeddable", "license", "publicStatsViewable", "publishAt",
                   "selfDeclaredMadeForKids", "containsSyntheticMedia")
_QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded", "uploadLimitExceeded"}
_RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "backendError"}
_AUTH_REASONS = {"authError", "insufficientPermissions", "forbidden", "youtubeSignupRequired",
                 "channelNotFound" }
UNIT = 256 * 1024
# Google OAuth error codes the owner can fix by hand (explain_auth_problem)
AUTH_PROBLEMS = ("invalid_grant", "access_denied", "missing_scope", "no_channel")


class QuotaExceeded(PublisherError):
    """Daily quota exhausted: stop now, continue tomorrow (not retried inside the step)."""

    retryable_transport = False

    def __init__(self, msg: str):
        super().__init__("transport", msg)


# ---- error classification -------------------------------------------------------------------

def _reason(content: Any) -> str:
    try:
        data = json.loads(content.decode("utf-8") if isinstance(content, bytes) else content)
        err = data.get("error") or {}
        errs = err.get("errors") or []
        if errs and errs[0].get("reason"):
            return str(errs[0]["reason"])
        return str(err.get("status") or "")
    except Exception:
        return ""


def classify_status(status: int, content: Any, op: str) -> PublisherError:
    """PublisherError for an HTTP status (+ API error reason)."""
    reason = _reason(content)
    msg = f"youtube {op}: HTTP {status}" + (f" {reason}" if reason else "")
    if status == 401:
        return PublisherError("auth", msg)
    if status == 403:
        if reason in _QUOTA_REASONS:
            return QuotaExceeded(msg)
        if reason in _RATE_REASONS:
            return PublisherError("transport", msg)
        if reason in _AUTH_REASONS:
            return PublisherError("auth", msg)
        return PublisherError("data", msg)
    if status == 429 or status >= 500:
        return PublisherError("transport", msg)
    return PublisherError("data", msg)


def classify_exception(e: BaseException, op: str) -> PublisherError:
    """PublisherError for any exception raised by the client stack (never leaks contents)."""
    if isinstance(e, PublisherError):
        return e
    try:
        from googleapiclient.errors import HttpError
        if isinstance(e, HttpError):
            return classify_status(int(e.resp.status), e.content, op)
    except ImportError:  # pragma: no cover
        pass
    try:
        from google.auth import exceptions as gae
        if isinstance(e, gae.RefreshError):
            first = str(e.args[0]) if e.args else ""
            problem = next((p for p in AUTH_PROBLEMS if p in first), None)
            return PublisherError("auth", f"youtube {op}: token refresh failed"
                                  + (f" ({problem})" if problem else ""))
        if isinstance(e, gae.TransportError):
            return PublisherError("transport", f"youtube {op}: the connection failed; check your network and retry")
    except ImportError:  # pragma: no cover
        pass
    try:
        import httplib2
        if isinstance(e, httplib2.HttpLib2Error):
            return PublisherError("transport", f"youtube {op}: the connection failed; check your network and retry")
    except ImportError:  # pragma: no cover
        pass
    if isinstance(e, (OSError, TimeoutError, ConnectionError)):
        return PublisherError("transport", f"youtube {op}: the connection failed; check your network and retry")
    return PublisherError("data", f"youtube {op}: an unexpected response; update Elsa or ask for help")


# ---- credentials ----------------------------------------------------------------------------

def read_token(token_path: str | Path | None):
    """Validate the saved login offline, without reading a separate client file."""
    if not token_path:
        raise PublisherError("auth", "No YouTube token path is configured. " + AUTHORIZE_HINT)
    p = Path(str(token_path)).expanduser()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PublisherError("auth", "No saved YouTube login was found. " + AUTHORIZE_HINT) from None
    except OSError:
        raise PublisherError("auth", "The YouTube login file could not be read. "
                             "Check its permissions or " + AUTHORIZE_HINT) from None
    except ValueError:
        data = None
    required = ("token", "refresh_token", "expiry")
    if isinstance(data, dict) and data.get("type") != signin.TOKEN_TYPE:
        required += ("client_id", "client_secret")
    if (not isinstance(data, dict)
            or data.get("type") not in (None, signin.TOKEN_TYPE, "authorized_user")
            or any(not isinstance(data.get(key), str) or not data[key].strip() for key in required)):
        raise PublisherError("auth", "The saved YouTube login is malformed. " + AUTHORIZE_HINT)
    try:
        expiry = parse_iso(data["expiry"]).astimezone(timezone.utc).replace(tzinfo=None)
    except (ValueError, OverflowError):
        raise PublisherError("auth", "The saved YouTube login has an invalid expiration date. "
                             + AUTHORIZE_HINT) from None
    data["scopes"] = signin.require_scopes(data.get("scopes"))
    return p, data, expiry


def load_credentials(token_path: str | None) -> Any:
    """Load either token kind and refresh when needed. Never promotes missing scopes."""
    path, data, expiry = read_token(token_path)
    if data.get("type") == signin.TOKEN_TYPE:
        creds = signin.credentials(data, expiry, path)
    else:
        from google.oauth2.credentials import Credentials
        data["expiry"] = expiry.isoformat() + "Z"
        try:
            creds = Credentials.from_authorized_user_info(data, data["scopes"])
        except (ValueError, TypeError):
            raise PublisherError("auth", "The saved YouTube login is malformed. " + AUTHORIZE_HINT) from None
    if not creds.valid:
        try:
            if data.get("type") == signin.TOKEN_TYPE:
                creds.refresh(None)
            else:
                from google.auth.transport.requests import Request
                creds.refresh(Request())
                granted = creds.granted_scopes
                if granted is not None:
                    signin.require_scopes(granted)
                _write_token(path, creds.to_json())
        except Exception as e:
            raise classify_exception(e, "token refresh") from None
    return creds


def _write_token(path: Path, text: str) -> None:
    atomic_write(path, text)  # The temporary file is created with mode 0600.


def _valid_session_uri(uri: Any) -> bool:
    # Reject characters that URL parsers or transports can strip or interpret differently.
    if not isinstance(uri, str) or any(ord(c) <= 32 or ord(c) == 127 for c in uri):
        return False
    try:
        parsed = urlsplit(uri)
        host = parsed.hostname
        return (parsed.scheme == "https"
                and host in {"www.googleapis.com", "youtube.googleapis.com"}
                and parsed.netloc.lower() in {host, f"{host}:443"})
    except ValueError:
        return False


# ---- the publisher --------------------------------------------------------------------------

class YouTubePublisher(Publisher):
    name = "youtube"

    def __init__(self, config: dict[str, Any] | None = None, costs: Any = None, *,
                 service: Any = None, http: Any = None, credentials: Any = None):
        """config = the `youtube` config section. Tests pass `service` (built over an
        HttpMockSequence); `http` defaults to the service's authorized HTTP object."""
        self.cfg = dict(config or {})
        self.costs = costs
        self._service = service
        self._credentials = credentials
        self._http_obj = http
        self._channel: str | None = None
        self._uploads_playlist: str | None = None
        self._playlists: dict[str, str] = {}
        mb = float(self.cfg.get("chunk_size_mb") or 8)
        self.chunk_size = max(UNIT, int(mb * 1024 * 1024) // UNIT * UNIT)

    # ---- plumbing ----------------------------------------------------------------------
    def svc(self) -> Any:
        if self._service is None:
            from googleapiclient.discovery import build
            creds = self._credentials or load_credentials(self.cfg.get("token_path"))
            try:
                self._service = build("youtube", "v3", credentials=creds, cache_discovery=False,
                                      static_discovery=True)
            except Exception as e:
                raise classify_exception(e, "build") from None
        return self._service

    def http(self) -> Any:
        return self._http_obj if self._http_obj is not None else self.svc()._http

    def _quota(self, api: str) -> None:
        units = API_COSTS.get(api, 0)
        upload_calls = UPLOAD_API_CALLS.get(api, 0)
        if self.costs is not None and (units or upload_calls):
            self.costs.add("youtube_quota", op=api, units=units, upload_calls=upload_calls,
                           model="youtube")

    def _exec(self, api: str, make: Callable[[Any], Any]) -> Any:
        """Build a request with the service and execute it; errors classified; quota logged."""
        self._quota(api)
        try:
            return make(self.svc()).execute(num_retries=0)
        except (PublisherError, ImportError):
            raise
        except Exception as e:
            raise classify_exception(e, api) from None

    def _raw(self, op: str, uri: str, method: str, body: Any = None,
             headers: dict[str, str] | None = None) -> tuple[Any, bytes]:
        try:
            # A validated resumable URL must not forward probes or bytes to a different URL.
            options = {"redirections": 0} if op in ("upload.status", "upload.chunk") else {}
            resp, content = self.http().request(uri, method=method, body=body,
                                                headers=headers or {}, **options)
        except Exception as e:
            raise classify_exception(e, op) from None
        return resp, content if isinstance(content, bytes) else (content or "").encode("utf-8")

    # ---- Publisher -------------------------------------------------------------------------
    def channel_id(self) -> str:
        if self._channel is None:
            data = self._exec("channels.list", lambda s: s.channels().list(part="id,contentDetails",
                                                                              mine=True))
            items = data.get("items") or []
            if not items:
                raise PublisherError("auth", "no_channel: " + explain_auth_problem("no_channel", self.cfg))
            self._channel = str(items[0]["id"])
            self._uploads_playlist = ((items[0].get("contentDetails") or {})
                                      .get("relatedPlaylists") or {}).get("uploads")
        return self._channel

    def channel_info(self) -> dict[str, Any]:
        """{"id", "title", "handle"} of the channel the token acts on (one channels.list, 1 unit)."""
        data = self._exec("channels.list", lambda s: s.channels().list(
            part="id,snippet,contentDetails", mine=True))
        items = data.get("items", []) if isinstance(data, dict) else None
        if items == []:
            raise PublisherError("auth", "no_channel")
        if (not isinstance(items, list) or not isinstance(items[0], dict)
                or not isinstance(items[0].get("id"), str) or not items[0]["id"]):
            raise PublisherError("data", "YouTube did not return a valid channel.")
        it = items[0]
        sn = it.get("snippet") or {}
        details = it.get("contentDetails") or {}
        playlists = details.get("relatedPlaylists", {}) if isinstance(details, dict) else {}
        if not isinstance(sn, dict) or not isinstance(playlists, dict):
            raise PublisherError("data", "YouTube did not return valid channel details.")
        self._channel = it["id"]
        self._uploads_playlist = playlists.get("uploads")
        return {"id": self._channel, "title": sn.get("title"), "handle": sn.get("customUrl")}

    def start_upload(self, video_path, snippet, privacy="private", *,
                     contains_synthetic_media=None) -> str:
        if privacy != "private":
            raise PublisherError("data", "uploads are private by contract")
        from googleapiclient.http import MediaFileUpload
        path = Path(video_path)
        if not path.exists():
            raise PublisherError("data", f"video file missing: {path.name}")
        sn = {k: snippet[k] for k in SNIPPET_WRITABLE if k in snippet}
        if sn.get("defaultLanguage") and "defaultAudioLanguage" not in sn:
            sn["defaultAudioLanguage"] = sn["defaultLanguage"]
        body = {"snippet": sn,
                "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                           "embeddable": True, "license": "youtube"}}
        if contains_synthetic_media is not None:
            body["status"]["containsSyntheticMedia"] = contains_synthetic_media
        media = MediaFileUpload(str(path), mimetype="video/mp4", resumable=True,
                                chunksize=self.chunk_size)
        req = self.svc().videos().insert(part="snippet,status", body=body, media_body=media)
        headers = dict(req.headers)
        headers["X-Upload-Content-Type"] = "video/mp4"
        headers["X-Upload-Content-Length"] = str(path.stat().st_size)
        headers["content-length"] = str(len(req.body or ""))
        self._quota("videos.insert")
        resp, content = self._raw("videos.insert", req.uri, "POST", req.body, headers)
        status = int(resp.status)
        location = resp.get("location")
        if status == 200 and location:
            if not _valid_session_uri(location):
                raise PublisherError("data", "YouTube returned an untrusted upload session URL")
            return location
        raise classify_status(status, content, "videos.insert")

    def _query(self, session_uri: str, size: int | None) -> dict[str, Any]:
        if not _valid_session_uri(session_uri):
            return {"state": "invalid", "reason": "untrusted_session_uri"}
        total = str(size) if size is not None else "*"
        resp, content = self._raw("upload.status", session_uri, "PUT", b"",
                                  {"Content-Range": f"bytes */{total}", "Content-Length": "0"})
        status = int(resp.status)
        if status in (200, 201):
            vid = _video_id(content)
            if not vid:
                raise PublisherError("contract", "upload complete but no video id in the response")
            return {"state": "complete", "video_id": vid}
        if status == 308:
            rng = resp.get("range")
            offset = int(rng.rsplit("-", 1)[1]) + 1 if rng else 0
            return {"state": "incomplete", "offset": offset}
        if status in (404, 410):
            return {"state": "invalid"}
        raise classify_status(status, content, "upload.status")

    def upload_status(self, session_uri) -> dict[str, Any]:
        st = self._query(session_uri, None)
        st.pop("offset", None)
        return st

    def resume_upload(self, session_uri, video_path) -> str | None:
        if not _valid_session_uri(session_uri):
            raise PublisherError("data", "untrusted upload session URL")
        path = Path(video_path)
        size = path.stat().st_size
        st = self._query(session_uri, size)
        if st["state"] == "complete":
            return st["video_id"]
        if st["state"] == "invalid":
            raise PublisherError("data", "upload session invalid or expired")
        offset = int(st["offset"])
        stuck = 0
        since = progress.clock()
        progress.report(offset, size, "bytes", since=since, force=True)
        with open(path, "rb") as f:
            while True:
                f.seek(offset)
                chunk = f.read(self.chunk_size)
                end = offset + len(chunk) - 1
                final = end >= size - 1
                headers = {"Content-Range": f"bytes {offset}-{end}/{size}",
                           "Content-Length": str(len(chunk))}
                try:
                    resp, content = self._raw("upload.chunk", str(session_uri), "PUT", chunk, headers)
                except PublisherError as e:
                    if final and e.kind == "transport":
                        raise UploadOutcomeUnknown("response to the final chunk was lost",
                                                   str(session_uri)) from None
                    raise
                status = int(resp.status)
                if status in (200, 201):
                    vid = _video_id(content)
                    if not vid:
                        raise UploadOutcomeUnknown("final response has no video id", str(session_uri))
                    return vid
                if status == 308:
                    rng = resp.get("range")
                    new = int(rng.rsplit("-", 1)[1]) + 1 if rng else 0
                    stuck = stuck + 1 if new <= offset else 0
                    if stuck >= 3:
                        raise PublisherError("transport", "upload makes no progress")
                    offset = new
                    progress.report(offset, size, "bytes", since=since)
                    continue
                if status in (404, 410):
                    raise PublisherError("data", "upload session invalid or expired")
                if final and (status >= 500 or status == 429):
                    raise UploadOutcomeUnknown(f"final chunk answered HTTP {status}", str(session_uri))
                raise classify_status(status, content, "upload.chunk")

    def find_by_key(self, vp_key) -> str | None:
        from .publisher import vp_tag
        tag = vp_tag(vp_key)
        self.channel_id()
        uploads = self._uploads_playlist
        if not uploads:
            raise PublisherError("data", "youtube: channel has no uploads playlist")
        token = None
        for _ in range(int(self.cfg.get("uploads_scan_pages") or 4)):
            kw = {"part": "contentDetails", "playlistId": uploads, "maxResults": 50}
            if token:
                kw["pageToken"] = token
            page = self._exec("playlistItems.list", lambda s: s.playlistItems().list(**kw))
            ids = [it["contentDetails"]["videoId"] for it in page.get("items") or []
                   if (it.get("contentDetails") or {}).get("videoId")]
            if ids:
                vids = self._exec("videos.list", lambda s: s.videos().list(
                    part="snippet", id=",".join(ids), maxResults=50))
                for v in vids.get("items") or []:
                    if tag in ((v.get("snippet") or {}).get("tags") or []):
                        return str(v["id"])
            token = page.get("nextPageToken")
            if not token:
                break
        return None

    def get_video(self, video_id) -> dict[str, Any] | None:
        data = self._exec("videos.list", lambda s: s.videos().list(
            part="snippet,status,processingDetails,contentDetails", id=str(video_id)))
        items = data.get("items") or []
        if not items:
            return None
        v = items[0]
        sn = v.get("snippet") or {}
        st = v.get("status") or {}
        proc = (v.get("processingDetails") or {}).get("processingStatus")
        if not proc:
            proc = "succeeded" if st.get("uploadStatus") == "processed" else str(st.get("uploadStatus") or "unknown")
        snippet = {k: sn.get(k) for k in SNIPPET_FIELDS}
        snippet["tags"] = list(sn.get("tags") or [])
        snippet["description"] = sn.get("description") or ""
        status = {k: st.get(k) for k in ("privacyStatus", "uploadStatus", "publishAt",
                                       "containsSyntheticMedia") if k in st}
        cap = (v.get("contentDetails") or {}).get("caption")
        has_caps = None if cap is None else str(cap).lower() == "true"
        return {"snippet": snippet, "status": status, "processing": proc, "has_captions": has_caps}

    def _snippet(self, video_id: str) -> dict[str, Any]:
        data = self._exec("videos.list", lambda s: s.videos().list(part="snippet", id=str(video_id)))
        items = data.get("items") or []
        if not items:
            raise PublisherError("data", f"video {video_id} not found")
        return items[0].get("snippet") or {}

    def update_snippet(self, video_id, changes) -> None:
        unknown = set(changes) - set(SNIPPET_WRITABLE)
        if unknown:
            raise PublisherError("data", f"unknown snippet fields {sorted(unknown)}")
        cur = self._snippet(video_id)
        keep = [t for t in cur.get("tags") or [] if t.startswith("vp-")]
        new = {k: cur[k] for k in SNIPPET_WRITABLE if k in cur}
        new.update(changes)
        if not new.get("title") or not new.get("categoryId"):
            raise PublisherError("data", "videos.update needs title and categoryId")
        missing = [t for t in keep if t not in (new.get("tags") or [])]
        if missing:
            raise PublisherError("data", "update would drop the vp tag")
        self._exec("videos.update", lambda s: s.videos().update(
            part="snippet", body={"id": str(video_id), "snippet": new}))
        after = self._snippet(video_id)
        lost = [t for t in keep if t not in (after.get("tags") or [])]
        if lost:
            raise PublisherError("data", f"vp tag lost after update of {video_id}")

    def _caption_track(self, video_id: str, language: str) -> dict[str, Any] | None:
        data = self._exec("captions.list", lambda s: s.captions().list(part="snippet",
                                                                        videoId=str(video_id)))
        for c in data.get("items") or []:
            sn = c.get("snippet") or {}
            if sn.get("language") == language and str(sn.get("trackKind", "")).lower() != "asr":
                return c
        return None

    def set_captions(self, video_id, srt_path, language="ru", *, track_id=None, lookup=True) -> str:
        """track_id -> captions.update (450); lookup=False -> captions.insert (400) without a
        captions.list; otherwise list (50) + update/insert."""
        from googleapiclient.http import MediaFileUpload
        path = str(srt_path)
        if not Path(path).exists():
            raise PublisherError("data", "captions file missing")
        if track_id:
            track = {"id": str(track_id)}
        else:
            track = self._caption_track(video_id, language) if lookup else None
        media = MediaFileUpload(path, mimetype="application/octet-stream", resumable=False)
        if track:
            cid = str(track["id"])
            self._exec("captions.update", lambda s: s.captions().update(
                part="snippet", body={"id": cid, "snippet": {"isDraft": False}}, media_body=media))
            return cid
        res = self._exec("captions.insert", lambda s: s.captions().insert(
            part="snippet", body={"snippet": {"videoId": str(video_id), "language": language,
                                              "name": "", "isDraft": False}}, media_body=media))
        return str(res["id"])

    def has_caption_track(self, video_id, track_id=None, language="ru") -> bool:
        track = self._caption_track(video_id, language)
        return bool(track) and (track_id is None or str(track.get("id")) == str(track_id))

    def get_captions(self, video_id, language="ru") -> bytes | None:
        track = self._caption_track(video_id, language)
        if not track:
            return None
        data = self._exec("captions.download", lambda s: s.captions().download(
            id=str(track["id"]), tfmt="srt"))
        return data if isinstance(data, bytes) else str(data).encode("utf-8")

    def set_thumbnail(self, video_id, png_path) -> None:
        from googleapiclient.http import MediaFileUpload
        p = Path(png_path)
        if not p.exists():
            raise PublisherError("data", "thumbnail file missing")
        if p.stat().st_size >= 2 * 1024 * 1024:
            raise PublisherError("data", "thumbnail must be < 2 MB")
        media = MediaFileUpload(str(p), mimetype=thumbnail_mimetype(p), resumable=False)
        self._exec("thumbnails.set", lambda s: s.thumbnails().set(videoId=str(video_id),
                                                                  media_body=media))

    def set_synthetic_media(self, video_id, value: bool) -> None:
        data = self._exec("videos.list", lambda s: s.videos().list(part="status", id=str(video_id)))
        items = data.get("items") or []
        cur = (items[0].get("status") or {}) if items else {}
        if cur.get("privacyStatus") != "private" or cur.get("publishAt"):
            raise PublisherError("data", "video is no longer an unscheduled private draft")
        if cur.get("containsSyntheticMedia", False) == value:
            return
        proposed = {k: cur[k] for k in STATUS_WRITABLE if k in cur}
        proposed["containsSyntheticMedia"] = value
        self._exec("videos.update", lambda s: s.videos().update(
            part="status", body={"id": str(video_id), "status": proposed}))

    def ensure_playlist(self, title) -> str:
        if title in self._playlists:
            return self._playlists[title]
        token = None
        for _ in range(int(self.cfg.get("playlist_scan_pages") or 10)):
            kw = {"part": "snippet", "mine": True, "maxResults": 50}
            if token:
                kw["pageToken"] = token
            page = self._exec("playlists.list", lambda s: s.playlists().list(**kw))
            for pl in page.get("items") or []:
                if (pl.get("snippet") or {}).get("title") == title:
                    self._playlists[title] = str(pl["id"])
                    return self._playlists[title]
            token = page.get("nextPageToken")
            if not token:
                break
        res = self._exec("playlists.insert", lambda s: s.playlists().insert(
            part="snippet,status", body={"snippet": {"title": title},
                                         "status": {"privacyStatus": "private"}}))
        self._playlists[title] = str(res["id"])
        return self._playlists[title]

    def add_to_playlist(self, playlist_id, video_id) -> None:
        page = self._exec("playlistItems.list", lambda s: s.playlistItems().list(
            part="snippet", playlistId=str(playlist_id), videoId=str(video_id), maxResults=5))
        if page.get("items"):
            return
        self._exec("playlistItems.insert", lambda s: s.playlistItems().insert(
            part="snippet", body={"snippet": {"playlistId": str(playlist_id),
                                              "resourceId": {"kind": "youtube#video",
                                                             "videoId": str(video_id)}}}))

    def publish(self, video_id, when) -> None:
        data = self._exec("videos.list", lambda s: s.videos().list(part="status", id=str(video_id)))
        items = data.get("items") or []
        if not items:
            raise PublisherError("data", f"video {video_id} not found")
        cur = items[0].get("status") or {}
        new = {k: cur[k] for k in STATUS_WRITABLE if k in cur}
        if when == "now":
            new["privacyStatus"] = "public"
            new.pop("publishAt", None)
        else:
            try:
                at = parse_iso(str(when)).astimezone(timezone.utc)
            except ValueError:
                raise PublisherError("data", f"bad publish time {when!r}") from None
            new["privacyStatus"] = "private"
            new["publishAt"] = at.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self._exec("videos.update", lambda s: s.videos().update(
            part="status", body={"id": str(video_id), "status": new}))


def _video_id(content: bytes) -> str | None:
    try:
        data = json.loads(content.decode("utf-8"))
    except Exception:
        return None
    vid = data.get("id") if isinstance(data, dict) else None
    return str(vid) if vid else None


# ---- owner commands: authorize, convert-token, status -----------------------------------------

AUTHORIZE_HINT = "Run `vp youtube authorize` to sign in in your browser."
CONNECTION_FILE = "youtube_connection.json"   # <vp_home>: last known login problem, for doctor
LOGIN_TIMEOUT_S = signin.LOGIN_TIMEOUT_S


def auth_problem(text: Any) -> str | None:
    s = str(text or "")
    return next((p for p in AUTH_PROBLEMS if p in s), None)


def explain_auth_problem(problem: str, yt: dict[str, Any]) -> str:
    """Plain words plus a next step, without guessing the person's Google settings."""
    if problem == "no_channel":
        return ("This Google account has no YouTube channel. Create a channel on YouTube or "
                "choose an account with a channel, then run `vp youtube authorize` again.")
    if problem == "access_denied" and yt.get("client_secrets_path"):
        return (signin.SignInError(problem).msg + " If your own Google OAuth app is in Testing "
                "mode, also check that the account is on its test user list.")
    if problem in AUTH_PROBLEMS:
        return signin.SignInError(problem).msg
    return AUTHORIZE_HINT


def _connection_failure(e: PublisherError, yt: dict[str, Any]) -> tuple[str | None, str]:
    if isinstance(e, signin.SignInError):
        return (e.code if e.code in AUTH_PROBLEMS else None), e.msg
    problem = auth_problem(e.msg) if e.kind == "auth" else None
    if problem:
        return problem, explain_auth_problem(problem, yt)
    if e.kind == "auth":
        if "youtubeSignupRequired" in e.msg or "channelNotFound" in e.msg:
            return "no_channel", explain_auth_problem("no_channel", yt)
        if "insufficientPermissions" in e.msg:
            return "missing_scope", explain_auth_problem("missing_scope", yt)
        if e.msg.startswith("youtube channels.list:"):
            return "invalid_grant", explain_auth_problem("invalid_grant", yt)
        return None, e.msg if "vp youtube authorize" in e.msg else AUTHORIZE_HINT
    if isinstance(e, QuotaExceeded):
        return None, "The YouTube quota was used up. Wait for the daily reset and check again."
    if "HTTP 429" in e.msg or any(reason in e.msg for reason in _RATE_REASONS - {"backendError"}):
        return None, "YouTube is limiting requests. Wait a little and check again."
    if e.kind == "transport":
        return None, "Could not reach YouTube. Check your network and try again."
    return None, "YouTube sent an unexpected reply. Try again or ask for help if it persists."


def _norm_handle(h: Any) -> str:
    s = str(h or "").strip().lower()
    return s if not s or s.startswith("@") else "@" + s


def handle_warning(expected: Any, actual: Any) -> str | None:
    """Warning when the signed-in channel's handle differs from youtube.expected_channel_handle
    (compared case-insensitively, '@' optional)."""
    if not expected or _norm_handle(expected) == _norm_handle(actual):
        return None
    return (f"WARNING: signed in to {actual or 'a channel without a handle'}, but "
            f"youtube.expected_channel_handle is {expected}. If this is the wrong channel, run "
            f"`vp youtube authorize` again and pick the right channel in the browser; if it is "
            f"right, change expected_channel_handle in config.yaml")


def record_connection(home: Any, ok: bool, problem: str | None) -> None:
    """Remember the last login result for doctor (no secrets: a flag, a code, a time)."""
    if not home:
        return
    from ..core.io import write_json
    try:
        # Doctor compares this to token mtime, so keep subsecond precision.
        write_json(Path(str(home)) / CONNECTION_FILE, {
            "ok": bool(ok), "problem": problem, "at": datetime.now(timezone.utc).isoformat(),
        })
    except OSError:
        pass
    if ok:
        from ..connections import remember
        remember("youtube", "oauth", home)   # Elsa's registry of connections; never fails this


def read_connection(home: Any) -> dict[str, Any] | None:
    if not home:
        return None
    from ..core.io import read_json
    try:
        data = read_json(Path(str(home)) / CONNECTION_FILE, default=None)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def status_detail(cfg: dict[str, Any], publisher: "YouTubePublisher | None" = None) -> dict[str, Any]:
    """{ok, message, problem, info, login_expires}. Never contains secret contents."""
    yt = cfg.get("youtube") or {}
    token = yt.get("token_path")
    if not token:
        return {"ok": False, "problem": None, "info": None, "login_expires": None,
                "message": "not connected: youtube.token_path is not set in config.yaml; " + AUTHORIZE_HINT}
    if not Path(str(token)).expanduser().is_file():
        return {"ok": False, "problem": None, "info": None, "login_expires": None,
                "message": "not connected: no token file at youtube.token_path; " + AUTHORIZE_HINT}
    detail = _channel_status(yt, publisher or YouTubePublisher(yt))
    detail["login_expires"] = None
    try:
        # Read after the channel check, which may have refreshed and saved a new end date.
        _, data, _ = read_token(token)
    except PublisherError:
        return detail
    if end := signin.saved_login_expiry(data):
        detail["login_expires"] = end.isoformat().replace("+00:00", "Z")
        warning = signin.login_expiry_warning(end)
        if warning:
            detail["message"] += "; WARNING: " + warning
        elif detail["ok"]:
            detail["message"] += f"; YouTube login ends on {end.date()} (UTC)"
    return detail


def _channel_status(yt: dict[str, Any], pub: "YouTubePublisher") -> dict[str, Any]:
    try:
        info = pub.channel_info()
    except PublisherError as e:
        problem, message = _connection_failure(e, yt)
        return {"ok": False, "problem": problem, "info": None,
                "message": "not connected: " + message}
    except ImportError:
        return {"ok": False, "problem": None, "info": None,
                "message": "not connected: Google client libraries are not installed. "
                           "Run the Elsa installer again, then retry."}
    expected = yt.get("channel_id")
    note = ""
    if expected and str(expected) != info["id"]:
        note = f"; WARNING: config youtube.channel_id is {expected} — uploads will be refused"
    hw = handle_warning(yt.get("expected_channel_handle"), info.get("handle"))
    if hw:
        note += "; " + hw
    handle = f" {info['handle']}" if info.get("handle") else ""
    return {"ok": True, "problem": None, "info": info,
            "message": f"connected: {info.get('title') or '?'}{handle} (channel {info['id']}){note}"}


def status(cfg: dict[str, Any], publisher: "YouTubePublisher | None" = None) -> tuple[bool, str]:
    """(connected, one-line message). Never prints or returns secret contents."""
    d = status_detail(cfg, publisher)
    return d["ok"], d["message"]


def fill_channel_id(cfg: dict[str, Any], channel_id: str, *, overwrite: bool,
                    out: Callable[[str], None] = print) -> None:
    """Write youtube.channel_id into <vp_home>/config.yaml (only that key)."""
    from ..core.config import set_config_value
    yt = cfg.get("youtube") or {}
    old = yt.get("channel_id")
    if old and (str(old) == channel_id or not overwrite):
        return
    path = set_config_value("youtube", "channel_id", channel_id, cfg.get("vp_home"))
    out(f"config: youtube.channel_id set to {channel_id} in {path}"
        + (f" (was {old})" if old else ""))


def fill_channel_handle(cfg: dict[str, Any], handle: Any, *,
                        out: Callable[[str], None] = print) -> None:
    """After a login the signed-in channel is THE channel: any channel the user chose (a test
    channel first, the real one later). Its @handle becomes youtube.expected_channel_handle, and
    the plate on the videos (brand.channel_plate) follows it while the plate is empty or still the
    previous channel's handle; a plate the user wrote themselves is kept."""
    from ..core.config import set_config_value
    h = _norm_handle(handle) if handle else None
    if not h:
        return
    old = (cfg.get("youtube") or {}).get("expected_channel_handle")
    plate = (cfg.get("brand") or {}).get("channel_plate")
    home = cfg.get("vp_home")
    if _norm_handle(old) != h:
        path = set_config_value("youtube", "expected_channel_handle", h, home)
        out(f"config: youtube.expected_channel_handle set to {h} in {path}"
            + (f" (was {old}: the channel was switched)" if old else ""))
    if not plate or (old and _norm_handle(plate) == _norm_handle(old) and _norm_handle(plate) != h):
        path = set_config_value("brand", "channel_plate", h, home)
        out(f"config: brand.channel_plate set to {h} in {path}")


# ---- the Google client file, for people who never edited a settings file -----------------------
# Code checks and installs only the named file; it never searches personal folders.
# The file's secret is never printed.

CLIENT_MAX_BYTES = 64 * 1024


CLIENT_ID = re.compile(r"[0-9]+-[a-z0-9]{32}\.apps\.googleusercontent\.com")
GOOGLE_AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"


def _read_client(path: Any) -> tuple[str | None, dict | None, str | None]:
    p = Path(str(path)).expanduser()
    fix = " Download a Desktop app client JSON from Google Cloud or remove the override to use Elsa sign-in."
    try:
        if not p.is_file():
            return None, None, f"The YouTube client file is missing or is not a file: {p}." + fix
        if p.stat().st_size > CLIENT_MAX_BYTES:
            return None, None, "The YouTube client file is too large to be a Google client JSON." + fix
        data = json.loads(p.read_text(encoding="utf-8"))
    except OSError:
        return None, None, "The YouTube client file could not be read. Check its permissions." + fix
    except ValueError:
        return None, None, "The YouTube client file is not valid JSON." + fix
    if not isinstance(data, dict):
        return None, None, "The YouTube client file must contain a JSON object." + fix
    if "installed" not in data and isinstance(data.get("web"), dict):
        return "web", None, "This client is for a Web application, not a Desktop app." + fix
    block = data.get("installed")
    if not isinstance(block, dict):
        return None, None, "The YouTube client file is missing its installed (Desktop app) section." + fix
    checks = (
        ("client_id", isinstance(block.get("client_id"), str) and CLIENT_ID.fullmatch(block["client_id"])),
        ("client_secret", isinstance(block.get("client_secret"), str) and block["client_secret"].strip()),
        ("auth_uri", block.get("auth_uri") in (GOOGLE_AUTH_URI, "https://accounts.google.com/o/oauth2/v2/auth")),
        ("token_uri", block.get("token_uri") in (GOOGLE_TOKEN_URI, "https://accounts.google.com/o/oauth2/token")),
    )
    broken = [key for key, valid in checks if not valid]
    if broken:
        return None, None, "The YouTube client file is missing or has invalid " + ", ".join(broken) + "." + fix
    return "installed", data, None


def client_kind(path: Any) -> str | None:
    """'installed' for a valid Google Desktop client, 'web' for the wrong type, or None."""
    return _read_client(path)[0] if path else None


def install_client(cfg: dict[str, Any], src: Any, out: Callable[[str], None] = print) -> int:
    """Copy a Desktop-app client file to youtube.client_secrets_path (owner-only permissions)."""
    from ..core.config import YOUTUBE_CLIENT_FILE
    from ..core.paths import vp_home
    yt = cfg.get("youtube") or {}
    dst_s = yt.get("client_secrets_path") or Path(cfg.get("vp_home") or vp_home()) / YOUTUBE_CLIENT_FILE
    kind, data, problem = _read_client(src)
    if kind != "installed":
        out(problem)
        return 2
    dst = Path(dst_s).expanduser()
    try:
        _, existing, _ = _read_client(dst)
        if existing == data and not dst.is_symlink():
            dst.chmod(stat.S_IRUSR | stat.S_IWUSR)
            out("the client file is already in place")
            return 0
        _write_token(dst, json.dumps(data))
    except OSError:
        out("Could not save the YouTube client file. Check the configured folder and its permissions.")
        return 2
    out("client file installed (contents not shown)")
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse
    from ..core.config import load_config
    ap = argparse.ArgumentParser(prog="vp youtube")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("authorize", help="sign in with Elsa in the browser (or use your own Desktop client)")
    cv = sub.add_parser("convert-token", help="Legacy pickle token -> JSON at youtube.token_path")
    cv.add_argument("pickle_path")
    st = sub.add_parser("status", help="check the signed-in channel online (read-only, 1 quota unit)")
    st.add_argument("--json", action="store_true",
                    help="{connected, message, problem, login_expires}; always exit 0 (a read-out)")
    sub.add_parser("disconnect", help="revoke the login at Google and delete the local token")
    sub.add_parser("client-find", help="check only the configured Desktop client file")
    ci = sub.add_parser("client-install", help="install a Desktop client from an explicit JSON file path")
    ci.add_argument("path", help="path to the Google Desktop client JSON (quote paths with spaces, "
                                 "or drag the file into the terminal)")
    args = ap.parse_args(argv)
    cfg = load_config()
    if args.cmd == "client-find":
        here = (cfg.get("youtube") or {}).get("client_secrets_path")
        installed = client_kind(here) == "installed"
        print(f"in place: {here}" if installed else "not needed")
        return 0
    if args.cmd == "client-install":
        return install_client(cfg, args.path)
    if args.cmd == "status":
        d = status_detail(cfg)
        if not args.json:
            print(d["message"])
        if d["ok"] or d["problem"]:
            record_connection(cfg.get("vp_home"), d["ok"], d["problem"])
        if d["ok"]:
            try:
                fill_channel_id(cfg, d["info"]["id"], overwrite=False)
            except OSError:
                d["message"] += ("; the channel was verified, but config.yaml could not be updated. "
                                 "Check its permissions and run `vp youtube status` again.")
                if not args.json:
                    print("The channel was verified, but config.yaml could not be updated. "
                          "Check its permissions and run `vp youtube status` again.")
        if args.json:
            # Not connected is an answer, not a failure: the first session of a new install checks
            # this, and a nonzero exit showed as "failed" in the person's dialog (2026-12-04, C1).
            print(json.dumps({"connected": bool(d["ok"]), "message": d["message"],
                              "problem": d["problem"] and str(d["problem"]),
                              "login_expires": d["login_expires"]}, ensure_ascii=False))
            return 0
        return 0 if d["ok"] else 2
    if args.cmd == "authorize":
        return authorize(cfg)
    if args.cmd == "disconnect":
        return disconnect(cfg)
    return _convert(args, cfg.get("youtube") or {})  # pragma: no cover - owner's Legacy file


def _login(secrets: str) -> Any:  # pragma: no cover - opens a browser
    from google_auth_oauthlib.flow import InstalledAppFlow
    flow = InstalledAppFlow.from_client_secrets_file(str(Path(secrets).expanduser()), SCOPES)
    return flow.run_local_server(host="127.0.0.1", port=0, open_browser=True,
                                 authorization_prompt_message="", timeout_seconds=LOGIN_TIMEOUT_S)


def authorize(cfg: dict[str, Any], login: Callable[[str], Any] | None = None,
              publisher: "YouTubePublisher | None" = None, out: Callable[[str], None] = print) -> int:
    """Browser login -> token file; then the channel: id written to config, title and handle
    printed, handle compared. Save the new login only once the channel has been verified."""
    yt = cfg.get("youtube") or {}
    home = cfg.get("vp_home")
    token_path = yt.get("token_path")
    if not token_path:
        out("Set youtube.token_path in config.yaml, then run `vp youtube authorize` again.")
        return 2
    secrets = yt.get("client_secrets_path")
    if secrets:
        kind, _, problem = _read_client(secrets)
        if kind != "installed":
            out(problem)
            return 2

    def announce():
        out("A browser will open. Choose the Google account with your YouTube channel and "
            f"allow both YouTube permissions. You have {LOGIN_TIMEOUT_S // 60} minutes.")

    checked_channel = False
    try:
        if secrets:
            announce()
            creds = (login or _login)(str(secrets))
            granted = getattr(creds, "granted_scopes", None)
            signin.require_scopes(granted if granted is not None else getattr(creds, "scopes", None))
        else:
            data = signin.authorize(announce)
            expiry = parse_iso(data["expiry"]).replace(tzinfo=None)
            creds = signin.credentials(data, expiry, None)
        pub = publisher or YouTubePublisher(yt, credentials=creds)
        info = pub.channel_info()
        checked_channel = True
        _write_token(Path(token_path).expanduser(), creds.to_json())
    except PublisherError as e:
        problem, message = _connection_failure(e, yt)
        out(message)
        if not Path(token_path).expanduser().is_file() and problem:
            record_connection(home, False, problem)
        return 2
    except (KeyboardInterrupt, EOFError):
        out("YouTube sign-in was cancelled. " + AUTHORIZE_HINT)
        return 2
    except ImportError:
        out("Google client libraries are missing. Run the Elsa installer again, then retry.")
        return 2
    except Exception as e:  # Do not echo OAuth or browser exception contents.
        problem = auth_problem(getattr(e, "error", None)) or auth_problem(e)
        if checked_channel:
            out("Could not save the YouTube login. Check permissions on the token folder and retry.")
        elif hasattr(e, "old_scope") and hasattr(e, "new_scope"):
            out(explain_auth_problem("missing_scope", yt))
        elif type(e).__name__ == "WSGITimeoutError" or isinstance(e, TimeoutError):
            out(signin.SignInError("timeout").msg)
        elif problem:
            out(explain_auth_problem(problem, yt))
            if not Path(token_path).expanduser().is_file():
                record_connection(home, False, problem)
        elif type(e).__name__ == "MismatchingStateError":
            out(signin.SignInError("state_mismatch").msg)
        else:
            out("Could not finish signing in to Google. Check your network and " + AUTHORIZE_HINT)
        return 2
    out("token written (contents not shown)")
    record_connection(home, True, None)
    handle = f" {info['handle']}" if info.get("handle") else ""
    out(f"connected: {info.get('title') or '?'}{handle} (channel {info['id']})")
    try:
        fill_channel_id(cfg, info["id"], overwrite=True, out=out)
        fill_channel_handle(cfg, info.get("handle"), out=out)
    except OSError:
        out("The login was saved, but config.yaml could not be updated. Check its permissions and "
            "run `vp youtube status` again.")
        return 2
    return 0


REVOKE_URL = "https://oauth2.googleapis.com/revoke"
PERMISSIONS_URL = "https://security.google.com/settings/security/permissions"


def _revoke_at_google(token: str, timeout: float = 15.0) -> tuple[bool, str]:  # pragma: no cover - network
    """POST token=... to Google's revoke endpoint. Returns (ok, short reason); never the token."""
    import urllib.error
    import urllib.parse
    import urllib.request
    req = urllib.request.Request(
        REVOKE_URL, data=urllib.parse.urlencode({"token": token}).encode("ascii"), method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with signin._open(req, timeout=timeout) as r:
            return (200 <= r.status < 300), f"http {r.status}"
    except urllib.error.HTTPError as e:
        # 400 invalid_token: Google no longer knows it (already revoked or expired) — access is gone
        return e.code == 400, f"http {e.code}"
    except (urllib.error.URLError, OSError, ValueError):
        return False, "network connection failed"


def disconnect(cfg: dict[str, Any], revoke: Callable[[str], tuple[bool, str]] | None = None,
               out: Callable[[str], None] = print) -> int:
    """`vp youtube disconnect`: revoke the saved login at Google, then delete the local token file
    and the remembered connection state. The token is never printed. On a network failure the local
    files are still deleted and the person is told where to remove the access by hand."""
    yt = cfg.get("youtube") or {}
    home = cfg.get("vp_home")
    token_path = Path(str(yt.get("token_path") or "")).expanduser() if yt.get("token_path") else None
    secret = None
    if token_path and token_path.is_file():
        try:
            data = json.loads(token_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                secret = data.get("refresh_token") or data.get("token")
        except (OSError, ValueError, UnicodeDecodeError):
            secret = None
    revoked, why = False, "no saved login"
    if secret:
        try:
            revoked, why = (revoke or _revoke_at_google)(str(secret))
        except Exception:  # Never let a revoke error stop the local cleanup.
            revoked, why = False, "the revocation request failed"
    secret = None
    removed = []
    could_not_delete = False
    for p in ([token_path] if token_path else []) + ([Path(str(home)) / CONNECTION_FILE] if home else []):
        try:
            if p.is_file():
                p.unlink()
                removed.append(p.name)
        except OSError:
            could_not_delete = True
    if home and (revoked or removed):
        from ..connections import forget
        forget("youtube", "oauth", home)   # history kept, marked removed
    if revoked:
        out("revoked: Google no longer accepts this plugin's access to your YouTube channel")
    elif why == "no saved login":
        out("no saved YouTube login was found on this Mac")
    else:
        out(f"Could not revoke the login at Google. Remove it by hand: open "
            f"{PERMISSIONS_URL}, find AI Movie Company and choose «Remove access».")
    out("deleted on this Mac: " + (", ".join(removed) if removed else "nothing (no files were there)")
        + ". Captions and videos in your project folders are yours and were not touched; the plugin "
          "keeps no other YouTube data.")
    if could_not_delete:
        out("Could not delete all local login files. Check permissions and run `vp youtube disconnect` again.")
    out("to connect again: `vp youtube authorize`")
    return 0 if not could_not_delete and (revoked or why == "no saved login") else 2


def _convert(args: Any, yt: dict[str, Any]) -> int:  # pragma: no cover - owner's Legacy file
    token_path = yt.get("token_path")
    if not token_path:
        print("set youtube.token_path in <vp_home>/config.yaml first")
        return 2
    import pickle
    with open(args.pickle_path, "rb") as f:  # the owner's own Legacy token file
        creds = pickle.load(f)
    _write_token(Path(token_path).expanduser(), creds.to_json())
    print("token written (contents not shown)")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
