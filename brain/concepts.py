"""Small offline software vocabulary. Concept matches are weaker than literal keys."""
import re
import unicodedata

# Keep multiword terms intact before removing stop words (e.g. sign in vs sign out).
_GROUPS = (
    "color|colour|colors|colours|palette|color scheme|colour scheme",
    "website|web site|site|homepage|webpage",
    "queues|queue",
    "interface|ui",
    "auth|authentication|authenticate|signin|sign in|log in|login|sso|oauth",
    "authorization|authorize|permissions|permission|access control|rbac|acl|allowed to",
    "database|databases|db|persistence|persistent storage|persistent data|datastore",
    "billing|payments|payment|invoicing|invoice|pay|checkout payment",
    "deploy|deployment|rollout|go live|ship to production|shipping software|release pipeline",
    "backup|backups|disaster recovery|restore|recovery|data recovery|recover lost data|snapshots",
    "notification|notifications|notify|notified|alert|alerts|alerting",
    "session timeout|idle timeout|inactivity timeout|auto logout|automatic logout|idle logout",
    "search|retrieval|searching|full text|lookup|information retrieval",
    "telemetry|observability|monitoring|monitor|instrumentation|tracing",
    "caching|cache|memoization|cached",
    "rate limiting|rate limit|throttling|throttle",
    "ci cd|continuous integration|continuous delivery",
    "localization|l10n|translation|translations",
    "i18n|internationalization",
    "accessibility|a11y|screen reader",
    "dependency|dependencies|packages",
    "encryption|encrypt|encrypted",
    "migration|migrations|schema change",
    "rollback|roll back|revert",
)
_INDEX = {phrase: i for i, group in enumerate(_GROUPS) for phrase in group.split("|")}
_MATCH = re.compile(r"\b(?:" + "|".join(sorted(_INDEX, key=len, reverse=True)) + r")\b")
_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|[\W_]+")


def concepts(text):
    normalized = _BOUNDARY.sub(" ", unicodedata.normalize("NFKC", text)).casefold()
    return {_INDEX[m.group()] for m in _MATCH.finditer(normalized)}
