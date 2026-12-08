"""What looks like a secret: the one list shared by the dialog journal (vp.journal), the structured
log (vp.core.log) and the information center's scrubber (vp.base.scrub).

Standard library only and no imports from the rest of the engine, so hook-side code can import it
with any Python (3.9+). hooks/journal_prompt.py keeps its own copy of SECRET_PATTERNS and
CARD_PATTERN (that hook file runs alone, before the engine is installed); a test compares them.

How the list is built (review of 2026-12-06):
  * every pattern is pure `re` (no code beside it), so the information center can run the same
    list as its second lock, and nothing here matches text that was already redacted
    (`<key>`, `[redacted]`, `[withheld ...]`);
  * long unbroken runs are withheld before secret patterns are applied; every pattern starts at a cheap anchor (a lookbehind for the start of a token, or a literal)
    and uses bounded lookaheads, so the cost is linear in the length of the text — no pattern
    re-scans a long run from each of its positions;
  * precision before width: a rule names a shape a secret really has (a name with `=` or `:`,
    a URL's user part, a flag, a known prefix). The old rule "any eight letters without i, l, o,
    across words" is gone: it removed a quarter of ordinary English. An invite code is still
    removed next to the word (invite, code, код, приглашение), as one upper-case token with a
    digit, and by exact value where the caller knows it.
Payment cards need the Luhn check, which is code: CARD_PATTERN finds candidates and `luhn`
decides (`redact` applies both).
"""
from __future__ import annotations

import re

# What a redacted value looks like afterwards: never a value again.
_DONE = r"(?![\"']?(?:<key>|\[redacted\]|\[withheld|\[long run))"
# Words that stand where a value would be in code and config, and are not one.
_WORD = r"(?!(?i:none|null|nil|true|false|undefined)(?![\w-]))"
# A name that CONTAINS one of these is the name of a secret: DB_PASSWORD, AWS_SECRET_ACCESS_KEY,
# HF_TOKEN, client_secret, x-api-key. Not: tokens (a count), tokenizer or author.
_MARK = (r"(?i:pass(?:word|wd|phrase)|pwd|secret|token(?!s|iz)|api[_.-]?key|access[_.-]?key|"
         r"private[_.-]?key|credential|auth(?!or)|парол[ьяюе]|токен(?!ы|ов|из)|секрет)")
_NAME = r"[A-Za-z0-9_.-]{0,40}?" + _MARK + r"[A-Za-z0-9_.-]{0,40}"
# the start of a name; the shell's own PWD / OLDPWD are folders, not passwords
_START = r"(?<![\w.-])(?!(?:OLD)?PWD(?![A-Za-z0-9_.-]))"
# a name written the way configuration writes it: with _ . - or a digit inside, or all capitals
_CONFIG = (r"(?:(?=[A-Za-z]{0,80}[_.0-9-])|(?=[A-Z0-9_.-]{2,80}(?![A-Za-z0-9_.-])))")
# Handle escaped quotes without mistaking them for the end of the value.
_QUOTED = r'''"(?:[^"\\\r\n]|\\[^\r\n])*(?:"|(?=\r?\n|\Z))|\x27(?:[^\x27\\\r\n]|\\[^\r\n])*(?:\x27|(?=\r?\n|\Z))'''
_INVITE = r"[a-hjkmnp-zA-HJKMNP-Z2-9]"     # the invite alphabet: no i, l, o, 0, 1

# keep in sync with hooks/journal_prompt.py SECRET_PATTERNS (a test compares them)
SECRET_PATTERNS = (
    # Retain the common no-END shape in the list for the independent center lock. The
    # scanner below also handles a closing line after a blank line (e.g. PGP armor).
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(?:(?!\r?\n[ \t]*\r?\n)[\s\S])*?"
    r"(?:-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----|(?=\r?\n[ \t]*\r?\n)|\Z)",
    # Authorization/Cookie headers, including horizontal padding and folded continuations.
    r"((?<![\w-])(?i:(?:proxy-)?authorization|(?:set-)?cookie)[\"']?)([ \t]*[:=][ \t]*(?:\r?\n[ \t]+)?)"
    + _DONE + r"(?:" + _QUOTED + r"|[^\s\"'][^\"'\r\n]*(?:\r?\n[ \t]+[^\"'\r\n]*)*)",
    # Bearer / Basic followed by a token (a digit or a base64 sign in it: not a sentence)
    r"(?i:\b(?:bearer|basic))\s+(?=[A-Za-z._~-]{0,300}[0-9+/=_])[A-Za-z0-9._~+/=-]{16,}",
    # URI userinfo includes token-as-username and a password already matched by a known value.
    r"((?<![\w.+-])[A-Za-z][A-Za-z0-9+.-]{0,20})(://)"
    r"(?!(?:<key>|\[redacted\])@)(?:<key>|\[redacted\]|[^\s/@\"'<>?#]){1,4096}(?=@)",
    r"((?<![\w-])curl\b[^\n]{0,300}?\s(?:-u|--user))([ =]{1,3})" + _DONE
    + r"(?:" + _QUOTED + r"|[^\s\"']{1,})",
    # --password X, --token=X, -api-key X
    r"((?<![A-Za-z0-9-])--?[A-Za-z0-9-]{0,40}?" + _MARK + r"[A-Za-z0-9-]{0,40})(=|\s{1,3})(?!-)"
    + _DONE + r"(?:" + _QUOTED + r"|[^\s\"']{1,})",
    # passphrase: several words, so the rest of the line
    r"((?<![\w.-])(?i:pass[ _-]?phrase))(\s{0,3}[:=]\s{0,3})(?!\s)" + _DONE + r"[^\n]{1,300}",
    # PIN and card check digits. An unpunctuated editing instruction can also say "pin N".
    r"((?<![\w.-])(?i:pin(?:[ _-]?code)?|cvv2?|cvc2?))([ \t]*[:=][ \t]*)[0-9]{3,8}(?![0-9A-Za-z])",
    r"((?<![\w.-])(?!(?i:pin[ \t]+[0-9]{3,8}[ \t]+(?:for|to)[ \t]+(?:the[ \t]+)?"
    r"(?:storyboard|timeline|canvas)\b))(?i:pin(?:[ _-]?code)?|cvv2?|cvc2?))"
    r"([ \t]+)[0-9]{3,8}(?![0-9A-Za-z])",
    # NAME=value — any name that contains a marker, quoted or not
    r"(" + _START + r"[\"']?" + _NAME + r"[\"']?)(\s{0,3}=\s{0,3})(?!=)" + _DONE + _WORD
    + r"(?:" + _QUOTED + r"|[^\s\"']{1,})",
    # "name": value and CONFIG_NAME: value — JSON, YAML, headers
    r"(" + _START + r"(?:[\"']" + _NAME + r"[\"']|" + _CONFIG + _NAME + r"))(\s{0,3}:\s{0,3})"
    + _DONE + _WORD + r"(?:" + _QUOTED + r"|[^\s\"',}\]]{1,})",
    # An exact secret label deserves protection even when the value is short.
    r"((?<![\w.-])(?i:password|passwd|pwd|secret|token|api[ _.-]?key|access[ _.-]?key|"
    r"private[ _.-]?key|credentials?|auth|парол[ьяюе]|токен|секрет))(\s{0,3}:\s{0,3})"
    + _DONE + _WORD + r"(?:" + _QUOTED + r"|[^\s\"',}\]]{1,})",
    # password: value in a sentence — only a value that does not read as a word
    r"(" + _START + _NAME + r")(\s{0,3}:\s{0,3})" + _DONE + _WORD
    + r"(?:" + _QUOTED + r"|(?=[^\s\"']{0,400}[0-9!@#$%^&*+/=~])[^\s\"']{4,}|[^\s\"']{16,})",
    # "password hunter2secret": the word, then something with letters and digits
    r"((?<![\w.-])(?i:password|passwd|пароль))(\s{1,3})" + _DONE
    + r"(?=[^\s\"']{0,200}[0-9])(?=[^\s\"']{0,200}[A-Za-z])[^\s\"']{8,}",
    # known prefixes
    r"(?<![A-Za-z0-9])sk[-_][A-Za-z0-9_-]{16,}",
    r"(?<![A-Za-z0-9])[rp]k_(?:live|test)_[A-Za-z0-9]{16,}",
    r"(?<![A-Za-z0-9])xi-[A-Za-z0-9]{16,}",
    r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{30,}",
    r"(?<![A-Za-z0-9])ya29\.[0-9A-Za-z._-]{20,}",
    r"(?<![A-Za-z0-9])gh[pousr]_[A-Za-z0-9]{30,}",
    r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{22,}",
    r"(?<![A-Za-z0-9])glpat-[A-Za-z0-9_-]{16,}",
    r"(?<![A-Za-z0-9])hf_[A-Za-z0-9]{20,}",
    r"(?<![A-Za-z0-9])(?:gsk_|whsec_|xai-)[A-Za-z0-9_-]{12,}",
    r"(?<![A-Za-z0-9])npm_[A-Za-z0-9]{20,}",
    r"(?<![A-Za-z0-9])pypi-[A-Za-z0-9_-]{20,}",
    r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![0-9A-Z])",
    r"(?<![A-Za-z0-9])xox[a-z]-[A-Za-z0-9-]{10,}",
    r"(?<![A-Za-z0-9])GOCSPX[-][A-Za-z0-9_-]{16,}",
    r"(?<![A-Za-z0-9])SG\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}",
    r"(?<![A-Za-z0-9])shp(?:at|ss|ca|pa)_[A-Za-z0-9]{20,}",
    r"(?<![A-Za-z0-9])dop_v1_[A-Za-z0-9]{20,}",
    r"(?<![0-9])[0-9]{8,10}:[A-Za-z0-9_-]{30,}",
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    # anything else long and random: 40+ characters with a capital AND a small letter AND a
    # digit. A file name (it has an extension), a folder (a slash follows), a slug or a git SHA
    # is not that.
    r"(?<![A-Za-z0-9_-])(?=[a-z0-9_-]{0,4096}[A-Z])(?=[A-Z0-9_-]{0,4096}[a-z])"
    r"(?=[A-Za-z_-]{0,4096}[0-9])[A-Za-z0-9_-]{40,}(?![A-Za-z0-9_-])"
    r"(?!/|\.[A-Za-z0-9]{1,5}(?![A-Za-z0-9_-]))",
    # an invite code next to its word: with a digit (spaces and hyphens allowed inside), or in
    # capitals
    r"((?<![\w.-])(?i:invit(?:e|ation)(?:\s+code)?|code|код(?:\s+(?:из\s+)?приглашения)?|"
    r"приглашени[еяю]))(\s{0,2}[:—–-]?\s{0,2})" + _DONE
    + r"(?:(?=[A-Za-z\s-]{0,24}[2-9])(?:" + _INVITE + r"[\s-]{0,2}){7}" + _INVITE
    + r"|[A-HJKMNP-Z](?:-?[A-HJKMNP-Z2-9]){7})(?![A-Za-z0-9])",
    # an invite code on its own: one token of eight capitals and digits, with both
    r"(?<![A-Za-z0-9-])(?=[A-HJKMNP-Z]{0,7}[2-9])(?=[2-9]{0,7}[A-HJKMNP-Z])[A-HJKMNP-Z2-9]{8}"
    r"(?![A-Za-z0-9-])",
    # the shape of a US social security number
    r"(?<![0-9-])[0-9]{3}-[0-9]{2}-[0-9]{4}(?![0-9-])",
)
COMPILED = tuple(re.compile(p) for p in SECRET_PATTERNS)
REDACTED = "[redacted]"

# keep in sync with hooks/journal_prompt.py CARD_PATTERN (a test compares them)
CARD_PATTERN = r"(?<![A-Za-z0-9.+-])(?:[0-9][ -]?){12,18}[0-9](?![A-Za-z0-9])"
CARD = re.compile(CARD_PATTERN)


def luhn(text: str) -> bool:
    """Do the digits of `text` (13 to 19 of them) pass the check every payment card passes?"""
    digits = [ord(c) - 48 for c in text if "0" <= c <= "9"]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


RUN_CAP = 4096
_NONSPACE = re.compile(r"\S+")


def withhold_long_runs(text: str) -> str:
    if len(text) <= RUN_CAP:
        return text
    def replace(match: "re.Match") -> str:
        length = match.end() - match.start()
        return match.group(0) if length <= RUN_CAP else f"[long run withheld: {length} chars]"
    return _NONSPACE.sub(replace, text)


_PEM_LINE = re.compile(
    r"(?P<begin>-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----)"
    r"|(?P<end>-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----)"
    r"|(?P<blank>\r?\n[ \t]*\r?\n)"
)


def redact_private_blocks(text: str, placeholder: str, check=None) -> tuple:
    """Prefer an END delimiter over internal empty lines, including in PGP armor."""
    if "-----BEGIN " not in text:
        return text, 0
    pieces = []
    copied = count = 0
    start = first_blank = None
    for m in _PEM_LINE.finditer(text):
        if check is not None:
            check()
        key = m.lastgroup
        if key == "blank":
            if start is not None and first_blank is None:
                first_blank = m.start()
            continue
        if start is not None:
            stop = m.end() if key == "end" else (m.start() if first_blank is None else first_blank)
            pieces.extend((text[copied:start], placeholder))
            copied = stop
            count += 1
        start = m.start() if key == "begin" else None
        first_blank = None
    if start is not None:
        pieces.extend((text[copied:start], placeholder))
        copied = len(text) if first_blank is None else first_blank
        count += 1
    return ("".join(pieces + [text[copied:]]), count) if pieces else (text, 0)


def redact_count(text: str, placeholder: str = REDACTED, check=None) -> tuple:
    """(text with everything that looks like a key, token, password or card number replaced by
    `placeholder`, how many replacements were made). A pattern with two groups (name, separator)
    keeps them and replaces only the value."""
    text = withhold_long_runs(text)
    text, made = redact_private_blocks(text, placeholder, check)
    for rx in COMPILED[1:]:
        if check is not None:
            check()
        if rx.groups >= 2:
            text, n = rx.subn(lambda m: f"{m.group(1)}{m.group(2)}{placeholder}", text)
        else:
            text, n = rx.subn(placeholder, text)
        made += n
    hits = [0]

    def card(m: "re.Match") -> str:
        if luhn(m.group(0)):
            hits[0] += 1
            return placeholder
        return m.group(0)

    text = CARD.sub(card, text)
    return text, made + hits[0]


def redact(text: str, placeholder: str = REDACTED, check=None) -> str:
    """Replace everything that looks like a key, token, password or card number."""
    return redact_count(text, placeholder, check=check)[0]


# Names of fields whose VALUE is a secret whatever it looks like (the log's rule).
SECRET_KEY_MARKERS = ("token", "secret", "password", "authorization", "api_key", "apikey", "cookie")
_SECRET_KEY_NAME = re.compile(_MARK)
SAFE_KEYS = frozenset({"vp_key", "input_tokens", "output_tokens", "cache_read_tokens",
                       "cache_write_tokens", "token_env", "chat_id_env"})


def is_secret_key(key: str) -> bool:
    k = key.lower()
    return k not in SAFE_KEYS and (bool(_SECRET_KEY_NAME.search(k)) or any(m in k for m in SECRET_KEY_MARKERS))
