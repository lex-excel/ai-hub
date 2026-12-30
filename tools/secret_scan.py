"""Shared high-confidence secret scan; findings never contain the matched value."""
from __future__ import annotations
import re
import json

SECRET_PATTERNS = (
    ("приватный ключ", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*\Z")),
    ("ключ OpenAI/DeepSeek", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("токен GitHub", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}")),
    ("токен GitHub", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("токен Slack", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}")),
    ("ключ AWS", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("ключ Google", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("токен GitLab", re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}")),
    ("токен Hugging Face", re.compile(r"\bhf_[A-Za-z0-9]{30,}")),
    ("токен npm", re.compile(r"\bnpm_[A-Za-z0-9]{30,}")),
    ("значение мастер-ключа", re.compile(r"(?im)^\s*LITELLM_MASTER_KEY[ \t]*=[ \t]*[^\s#][^\r\n]*")),
)
# Direct external context is not source code; conservative labels and arbitrary
# Bearer values are redacted there too. Code publication uses the precise list
# above to avoid treating placeholders or variable names as literal credentials.
CONTEXT_PATTERNS = (
    ("Bearer", re.compile(r"(?i)\bBearer[ \t]+[A-Za-z0-9._~+/=-]{8,}")),

)


# A quoted JSON secret field is stronger evidence than a generic code identifier.
# Treat every nonempty literal as secret except explicitly non-value references
# and narrow angle-bracket placeholders. Do not waive token-shaped evidence.
JSON_SECRET = re.compile(r'(?i)"(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|db[_-]?password|aws[_-]?secret[_-]?access[_-]?key|password|passwd|token|secret|authorization)"\s*:\s*("(?:\\.|[^"\\\r\n])*")(?=\s*[,}])')
ENV_REFERENCE = re.compile(r"(?:\$\{[A-Za-z_][A-Za-z0-9_]*\}|%[A-Za-z_][A-Za-z0-9_]*%|env:[A-Za-z_][A-Za-z0-9_]*|\$(?:env:)?[A-Za-z_][A-Za-z0-9_]*)")
JSON_PLACEHOLDERS = frozenset({"<DB_PASSWORD>", "<AWS_SECRET_ACCESS_KEY>", "<DATABASE_URL>", "<API_KEY>", "<TOKEN>", "<PASSWORD>", "<SECRET>", "<ACCESS_TOKEN>", "<CLIENT_SECRET>", "[REDACTED]", ""})


# Explicit environment assignments and HTTP Basic headers are high-confidence
# regardless of their credential's entropy. URI authority is scanned independently
# of field name; a URL with no password or only variable references is not a secret.
ASSIGNMENT_VALUE = r"""(?:"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|[^\s"'#,;]+)"""
ENV_ASSIGNMENT = re.compile(
    r"(?im)^[ \t]*(?:export[ \t]+)?(?:DB_PASSWORD|AWS_SECRET_ACCESS_KEY)[ \t]*[:=][ \t]*("
    + r"""(?:"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|[^\s"'#]+))""")
QUOTED_ENV_ASSIGNMENT = re.compile(
    r"""(?i)\b(?:DB_PASSWORD|AWS_SECRET_ACCESS_KEY)["']?[ \t]*[:=][ \t]*("(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*')""")
CONTEXT_ASSIGNMENT = re.compile(
    r"(?i)\b(?:db[_-]?password|aws[_-]?secret[_-]?access[_-]?key|api[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|client[_-]?secret|password|passwd|token|secret)"
    r"""["']?[ \t]*[:=][ \t]*(""" + ASSIGNMENT_VALUE + r")")
BASIC_HEADER = re.compile(
    r"""(?i)\bauthorization["']?[ \t]*[:=][ \t]*["']?Basic[ \t]+([A-Za-z0-9+/]{4,}={0,2})(?![A-Za-z0-9+/=])""")
DATABASE_AUTHORITY = re.compile(
    r"""(?i)\b(?:postgres(?:ql)?|mysql|mariadb|mssql|sqlserver|mongodb(?:\+srv)?|redis(?:s)?)(?:\+[a-z0-9_-]+)?://([^\s/"'<>?#@:]+):([^\s/"'<>?#@]+)@""")


def placeholder(value: str) -> bool:
    if value in JSON_PLACEHOLDERS or ENV_REFERENCE.fullmatch(value):
        return True
    # Header templates can contain a variable reference rather than a credential.
    parts = value.split(" ", 1)
    return (len(parts) == 2 and parts[0].lower() in ("basic", "bearer")
            and (parts[1] in JSON_PLACEHOLDERS or bool(ENV_REFERENCE.fullmatch(parts[1]))))


def assignment_secret(match: re.Match) -> bool:
    value = match.group(1)
    if value.startswith('"'):
        try:
            value = json.loads(value)
        except ValueError:
            return True
    elif value.startswith("'"):
        value = value[1:-1]
    return not placeholder(value)


def context_secret(match: re.Match) -> bool:
    value = match.group(1)
    explicit = re.match(r"(?i)(?:db[_-]?password|aws[_-]?secret[_-]?access[_-]?key)", match.group(0))
    return (explicit is not None or value.startswith(('"', "'")) or len(value) >= 4) and assignment_secret(match)


def database_secret(match: re.Match) -> bool:
    # A real password must not be waived merely because the username is a reference.
    return not placeholder(match.group(2))


def conditional_patterns(context):
    return (("database credential assignment", ENV_ASSIGNMENT, assignment_secret),
            ("database credential assignment", QUOTED_ENV_ASSIGNMENT, assignment_secret),
            ("HTTP Basic credential", BASIC_HEADER, lambda m: True),
            ("database URL password", DATABASE_AUTHORITY, database_secret),
            *((("labeled credential", CONTEXT_ASSIGNMENT, context_secret),) if context else ()))


def json_secret_value(match: re.Match) -> bool:
    try:
        value = json.loads(match.group(1))
    except (ValueError, TypeError):
        return True
    return not placeholder(value)


def find_secrets(text: str, *, context: bool = False) -> list[tuple[str, int]]:
    """Return only (kind, 1-based line), deduplicated; never echo values."""
    found = set()
    for label, pattern in SECRET_PATTERNS + (CONTEXT_PATTERNS if context else ()):
        for match in pattern.finditer(text):
            found.add((label, text.count("\n", 0, match.start()) + 1))
    for match in JSON_SECRET.finditer(text):
        if json_secret_value(match):
            found.add(("литеральное значение поля секрета JSON", text.count("\n", 0, match.start()) + 1))
    for label, pattern, predicate in conditional_patterns(context):
        for match in pattern.finditer(text):
            if predicate(match):
                found.add((label, text.count("\n", 0, match.start()) + 1))
    return sorted(found, key=lambda item: (item[1], item[0]))


def redact_secrets(text: str, *, context: bool = False) -> str:
    """Redact known token forms, including direct-context labels if requested."""
    def replace_json(match):
        if not json_secret_value(match):
            return match.group(0)
        return match.group(0)[:match.start(1)-match.start(0)] + '"[REDACTED]"'
    text = JSON_SECRET.sub(replace_json, text)
    for label, pattern in SECRET_PATTERNS + (CONTEXT_PATTERNS if context else ()):
        text = pattern.sub("[REDACTED]", text)
    for _, pattern, predicate in conditional_patterns(context):
        text = pattern.sub(lambda m: "[REDACTED]" if predicate(m) else m.group(0), text)
    return text
