"""The shapes of keys and passwords: one list, for everything that looks for one.

- redact() hides them in what the hooks copy into the vault (session-recap) or
  send to a model (daily-reflection), along with a few wider shapes: there,
  hiding too much costs nothing.
- find_secrets() gives the values that are secrets on sight. The night check
  masks them in the notes (controle.py), and a file that holds one stays out of
  the backup (_sans_secret.py): a false alarm edits a note, or leaves a file
  out, so only precise shapes.
- find_doubtful_secrets() gives the ones to ask about: reported, never masked.

Safety net, not a guarantee: a secret in an unusual format, or written as
plain prose, passes through.

Not a hook: installed next to them, never registered in settings.json.
"""
import re

MASK = "[REDACTED]"

# A private key, whole or cut before its end.
_ANY_PEM = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)", re.S)
# Too often something else for a note to be edited: hidden by redact() only.
_WIDER = [
    # Read once, from the start of the word that holds it: a long text takes a time in proportion to its length.
    (re.compile(r"(?<![\w-])(?=[\w-]+(?:\.[\w-]{10,}){2})([\w-]*?)\beyJ[\w-]{10,}(?:\.[\w-]{10,}){2}", re.A),
     r"\1" + MASK),
    # Raw 32-byte keys (EVM / Solana-style private keys). Also hides sha256
    # digests, an acceptable loss in a journal.
    (re.compile(r"\b(?:0x)?[0-9a-fA-F]{64}\b"), MASK),
    # Below, group 1 (the context) is kept and only the value is masked.
    (re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/=-]{20,}"), r"\1" + MASK),
    (re.compile(r"(://)[^:\s/\"'@]+:[^@\s\"'/]+(?=@)"), r"\1" + MASK),
    (re.compile(r"(?i)((?<![a-z])(?:password|passwd|pwd|secret|api_key|apikey|api-key|token|access_key|client_secret|private_key)"
                r"[\"'\\]{0,3}\s{0,2}[:=]\s{0,2}[\"'\\]{0,3})[^\s\"'\\,;&{}]{4,}"), r"\1" + MASK),
]


def redact(text):
    """Returns (masked_text, number_of_masks)."""
    whole = _ANY_PEM.sub(MASK, text)
    out, pos = [], 0
    for start, end, _ in find_secrets(whole):
        out += [whole[pos:start], MASK]
        pos = end
    out = "".join(out + [whole[pos:]])
    for rx, repl in _WIDER:
        out = rx.sub(repl, out)
    return out, max(0, out.count(MASK) - text.count(MASK))


# Shapes that are secrets on sight. Group "v" is the value, the rest of the match stays in the note.
SECRET_PATTERNS = [
    ("aws", re.compile(r"\b(?P<v>(?:AKIA|ASIA)[0-9A-Z]{16})\b")),
    ("github", re.compile(r"\b(?P<v>gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{50,})\b")),
    ("ia", re.compile(r"(?<![A-Za-z0-9_-])(?P<v>sk-(?:ant-|or-|proj-)?[A-Za-z0-9_-]{20,})")),
    ("stripe", re.compile(r"\b(?P<v>[sr]k_(?:live|test)_[A-Za-z0-9]{16,})\b")),
    ("slack", re.compile(r"\b(?P<v>xox[abposr]-[A-Za-z0-9-]{10,}|xapp-\d-[A-Z0-9]+-\d+-[a-f0-9]{40,})")),
    ("slack", re.compile(r"https://hooks\.slack\.com/(?:services|workflows)/(?P<v>[A-Za-z0-9/_-]{20,})")),
    ("google", re.compile(r"\b(?P<v>AIza[0-9A-Za-z_-]{35})(?![0-9A-Za-z_-])")),
    ("telegram", re.compile(r"(?<![A-Za-z0-9_-])(?P<v>\d{8,10}:[A-Za-z0-9_-]{35})(?![A-Za-z0-9_-])")),
    ("jwt", re.compile(r"(?<![A-Za-z0-9_-])(?P<v>eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})")),
    ("discord", re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d+/(?P<v>[A-Za-z0-9_-]{20,})")),
    ("url", re.compile(r"\b[a-z][a-z0-9+.-]{1,20}://[^:\s/\"'@<>]+:(?P<v>[^@\s\"'/<>]+)@", re.I)),
    ("bearer", re.compile(r"\bbearer\s+(?P<v>[A-Za-z0-9._~+/=-]{20,})", re.I)),
    # Services' key shapes (PostHog personal key, Neon, GitLab, Hugging Face,
    # Groq, xAI, SendGrid, DigitalOcean, Notion, Linear, Tavily, Stripe webhook,
    # Voyage, npm, PyPI, Docker Hub, Firecrawl, Perplexity, Replicate, Google's
    # client secret, Supabase, Mailgun, age, Resend, a Discord bot): a real vault
    # held one of them in clear, 2026-10-14.
    ("service", re.compile(
        r"\b(?P<v>phx_[A-Za-z0-9]{30,}|npg_[A-Za-z0-9]{12,}|glpat-[A-Za-z0-9_-]{20,}|hf_[A-Za-z0-9]{30,}|"
        r"gsk_[A-Za-z0-9]{40,}|xai-[A-Za-z0-9]{40,}|SG\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}|dop_v1_[a-f0-9]{60,}|"
        r"ntn_[A-Za-z0-9]{40,}|lin_api_[A-Za-z0-9]{30,}|tvly-[A-Za-z0-9-]{30,200}|whsec_[A-Za-z0-9+/=]{24,}|"
        r"pa-[A-Za-z0-9_]{40,}|npm_[A-Za-z0-9]{36}|pypi-AgE[A-Za-z0-9_-]{50,}|dckr_(?:pat|oat)_[A-Za-z0-9_-]{20,}|"
        r"fc-[a-f0-9]{32}|pplx-[A-Za-z0-9]{40,}|r8_[A-Za-z0-9]{30,}|GOCSPX-[A-Za-z0-9_-]{20,}|sbp_[a-f0-9]{40}|"
        r"sb_secret_[A-Za-z0-9_-]{20,}|key-[a-f0-9]{32}|AGE-SECRET-KEY-1[A-Z0-9]{50,}|"
        # Shapes an identifier could have too: a digit tells them apart.
        r"re_(?=\w*\d)[A-Za-z0-9]{6,}_[A-Za-z0-9]{16,}|"
        r"[MNO][TDjz](?=[A-Za-z_-]{0,25}\d)[A-Za-z0-9_-]{22,26}\.[A-Za-z0-9_-]{6,7}\.[A-Za-z0-9_-]{27,45})"
        r"(?![A-Za-z0-9_-])")),
    # The keyword alone or inside a name (TOKEN_KEY, DB_PASSWORD, JWT_SECRET).
    ("mot_de_passe", re.compile(
        r"(?<![A-Za-z0-9_])(?:[A-Za-z0-9]+_)*(?P<k>password|passwd|pwd|passphrase|mot de passe|mdp|secret|token|"
        r"api[_ -]?key|client[_-]?secret|private[_-]?key|access[_-]?key|(?<=_)pass)"
        r"(?:_(?:key|secret|token|value|pass|pwd|password))?[*_\"'`\\]{0,3}\s{0,2}[:=]\s{0,2}[*_\"'`\\]{0,3}"
        r"(?P<v>[^\s\"'`,;]+)", re.I)),
    # The same said in a sentence: "le mot de passe du wifi est X", "the password is X".
    ("mot_de_passe_dit", re.compile(
        r"\b(?:mot de passe|password|passwd|passphrase|mdp)[ \t]+(?:\S+[ \t]+){0,3}?(?:est|is|c['’]est)[ \t]+[:\"'`«]?[ \t]?"
        r"(?P<v>[^\s\"'`»,;]{6,})", re.I)),
]
_PEM = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----[ \t]*\r?\n(?P<v>(?:.*\n){1,200}?)"
                  r"[ \t]*-----END (?:[A-Z0-9]+ )*PRIVATE KEY-----")
# The same on one line, its line breaks written \n: a service account's JSON file.
_PEM_ONE_LINE = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----(?P<v>(?:\\{1,2}[nr]|[A-Za-z0-9+/= ]){60,}?)-----END ")
_PLACEHOLDERS = ("[secret", "[redacted", "${", "{{", "<", "***", "xxx", "voir", "see", "todo", "...", "…")
_EXAMPLE_WORDS = {"changeme", "change-me", "example", "exemple", "password", "motdepasse", "mot-de-passe",
                  "pass", "secret", "token", "null", "none", "true", "false", "tbd", "redacted", "masked"}
_HEX64 = re.compile(r"(?:0x)?[0-9a-fA-F]{64}")
STRONG_KEYWORDS = re.compile(r"password|passwd|pwd|pass|passphrase|mot de passe|mdp|api[_ -]?key|client[_-]?secret|"
                             r"private[_-]?key|access[_-]?key", re.I)


# What follows a keyword without being a value (calibrated on a real vault,
# 2026-10-14, where 55 of the 59 values masked were one of these): an environment
# variable's NAME, a reference to one, code that reads it, a path, an ARN, a date.
_REFERENCE = re.compile(
    r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$|^\$[{(]?[A-Za-z_]"
    r"|^(?:process\.env|import\.meta|os\.environ|env|config|this|self|req|res|body|ctx|secrets|vars|github|Joi)[.\[(]"
    r"|^[A-Za-z_][\w$]*(?:\.[A-Za-z_$][\w$]*)+(?:\[\w+)?(?::\d+(?:-\d+)?)?$|^[A-Za-z_]\w*=\w+$|[()]|\|\||=>|^arn:"
    r"|^/?[\w.<>-]+(?:/[\w.<>-]+)+(?::\d+(?:-\d+)?)?$|\$\{|&\w+=|^\d{4}-\d{2}-\d{2}"
    # A secret's NAME (pg-ledger-master-key, shop-api-token-key), not its value.
    r"|^[a-z0-9]+(?:[-_][a-z0-9]+)*[-_](?:key|keys|secret|token|pw|pwd|password|creds|seed|cert|pem)$")
# Never a value, quoted or not: the start of a path (~/.service-token) or of a command ($(./key.sh)), a list of
# names (|TOKEN=|...), the first line of a private key, the public address of a contract or a wallet.
_NOT_A_VALUE = re.compile(r"^(?:~/|\.{1,2}/|\$\(|\|\w+=|-----BEGIN|0x[0-9a-fA-F]{40}$)")
_FAKE_WORDS = ("example", "exemple", "changeme", "placeholder", "dummy", "fake", "sample", "your-", "your_", "votre", "xxxx",
               "…", "...")


def _at_random(value):
    """Small letters, capitals and digits mixed as a generator does (Kx9mPq.w7Zr3), not as a name does (config.apiKey2)."""
    kinds = ["a" if c.islower() else "A" if c.isupper() else "9" for c in value if c.isalnum()]
    return len(kinds) >= 8 and "9" in kinds and \
        sum(a != b for a, b in zip(kinds, kinds[1:])) >= 0.35 * (len(kinds) - 1)


def _is_example(value, after_keyword=False):
    low = value.lower().strip("*_.)")
    if not low or low.startswith(_PLACEHOLDERS + ("[",)) or low in _EXAMPLE_WORDS or any(w in low for w in _FAKE_WORDS) \
            or set(low) <= set("x*•.-_#") or _NOT_A_VALUE.match(value):
        return True
    bare = value.strip("*_.)}]\\").rstrip("=")
    if not after_keyword or not _REFERENCE.search(bare):
        return False
    # A path has a word between its slashes; base64, and a password with one sign in it, have none.
    return bool(re.search(r"(?:^|/)[a-z]{3,}(?:[./:]|$)", bare)) if "/" in bare else not _at_random(bare)


# "The password is ...": what is said of it more often than the password itself (sha256-hashed, 1Password).
_ABOUT_IT = re.compile(r"(?:hmac|sha|md|aes|rsa|base|utf|argon|pbkdf|bcrypt|scrypt|ed25519|v)-?\d|1password", re.I)


def _said_password(value):
    return len(value) >= 6 and re.search(r"\d", value) and re.search(r"[^\W\d_]", value) \
        and value[0] not in "*/[(<@" and not re.search(r"@\w+[.-]\w", value) and not _ABOUT_IT.match(value) \
        and not _is_example(value, after_keyword=True)


def _classes(value):
    return sum((any(c.islower() for c in value), any(c.isupper() for c in value),
                any(c.isdigit() for c in value), any(not c.isalnum() for c in value)))


def _jwt_header_has_alg(token):
    import base64
    head = token.split(".", 1)[0]
    try:
        return b'"alg"' in base64.urlsafe_b64decode(head + "=" * (-len(head) % 4))
    except (ValueError, TypeError):
        return False


def _value_span(m):
    """The value of a keyword match without the trailing markdown or prose punctuation."""
    start, end = m.span("v")
    while end > start and m.string[end - 1] in "*_.)":
        end -= 1
    return start, end


def _scan(text):
    """(start, end, kind, sure) for every candidate value, overlaps removed."""
    found = [m.span("v") + ("cle_privee", True) for m in _PEM_ONE_LINE.finditer(text)]
    for m in _PEM.finditer(text):
        pos = m.start("v")
        for line in m.group("v").split("\n"):
            body = line.strip()
            if body:
                s = pos + line.index(body)
                found.append((s, s + len(body), "cle_privee", True))
            pos += len(line) + 1
    for kind, rx in SECRET_PATTERNS:
        for m in rx.finditer(text):
            if kind == "mot_de_passe":
                token = re.split(r"[\s\"'`(]", text[max(0, m.start() - 120):m.start()])[-1]
                if token.startswith("arn:"):
                    continue  # ...:secret:name-AbC123 names a secret in an ARN, it is not one
                start, end = _value_span(m)
                value = text[start:end]
                strong = bool(STRONG_KEYWORDS.fullmatch(m.group("k")))
                # A quoted value after a password keyword is a literal ("Password": "...").
                literal = strong and text[start - 1:start] in ("\"", "'") and text[m.end("v"):m.end("v") + 1] == text[start - 1]
                if _is_example(value, after_keyword=not literal):
                    continue
                if _HEX64.fullmatch(value):
                    found.append((start, end, kind, False))
                elif len(value) >= 8 and _classes(value) >= 2:
                    # One or two plain words ("Keychain", "non-retryable"), or after "secret" or
                    # "token" a lowercase name (pg-ledger-master) or words and a number (USDT-BEP20,
                    # Santa-2026): a label more often than a password; reported, never masked.
                    label = (len(value) < 16 and re.fullmatch(r"[^\W\d_]+(?:[-_][^\W\d_]+){0,2}", value)) or \
                        (not strong and (re.fullmatch(r"[a-z0-9]+(?:[-_][a-z0-9]+){2,}", value) or len(value) < 16
                                         and re.fullmatch(r"[^\W\d_]+(?:[-_][^\W\d_]*)?\d{0,4}", value)))
                    found.append((start, end, kind, bool(literal or not label)))
                elif len(value) >= 4 and (len(value) < 8 or strong) \
                        and not re.fullmatch(r"[a-zà-ÿ]+(?:-[a-zà-ÿ]+)*|[A-Z]{2,6}|\d{1,7}", value):
                    # A short lowercase word after "token =" is prose, a short capital one a
                    # coin ("token": "USDT"), a few digits a count.
                    found.append((start, end, kind, False))
                continue
            if kind == "mot_de_passe_dit":
                start, end = _value_span(m)
                if _said_password(text[start:end]):
                    found.append((start, end, "mot_de_passe", True))
                continue
            start, end = m.span("v")
            value = text[start:end]
            if _is_example(value, after_keyword=kind in ("url", "bearer")) or (kind in ("url", "bearer") and len(value) < 3):
                continue
            if kind == "jwt" and not _jwt_header_has_alg(value):
                continue
            found.append((start, end, kind, True))
    found.sort(key=lambda f: (f[0], -f[1]))
    kept = []
    for f in found:
        if kept and f[0] < kept[-1][1]:
            continue
        kept.append(f)
    return kept


def find_secrets(text):
    """[(start, end, kind)] of the secret VALUES in text, high precision only."""
    return [(s, e, k) for s, e, k, sure in _scan(text) if sure]


def find_doubtful_secrets(text):
    """[(start, end, kind)] of values that may be secrets (short value after a
    keyword, a 64-hex digest next to one): reported, never masked."""
    return [(s, e, k) for s, e, k, sure in _scan(text) if not sure]
