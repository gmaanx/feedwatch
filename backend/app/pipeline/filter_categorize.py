import re
from typing import Any

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(value: str) -> str:
    slug = _SLUG_RE.sub("-", value.strip().lower()).strip("-")
    return slug or "uncategorized"


def _evaluate_rule(record_data: dict[str, Any], rule: dict[str, Any]) -> bool:
    field = str(rule.get("field", "*"))
    operator = str(rule.get("operator", "contains")).lower()
    expected = rule.get("value")

    if field == "*":
        haystack = " ".join(
            str(v)
            for v in record_data.values()
            if isinstance(v, (str, int, float)) and v is not None
        )
        actual: Any = haystack
    else:
        actual = record_data.get(field)

    if operator == "exists":
        want_exists = True if expected is None else bool(expected)
        exists = actual is not None and actual != "" and actual != []
        return exists if want_exists else not exists

    if actual is None:
        return operator in {"not_equals", "not_contains"}

    if operator == "equals":
        return str(actual).lower() == str(expected).lower()
    if operator == "not_equals":
        return str(actual).lower() != str(expected).lower()
    if operator == "contains":
        if isinstance(actual, list):
            return any(str(expected).lower() in str(x).lower() for x in actual)
        return str(expected).lower() in str(actual).lower()
    if operator == "not_contains":
        if isinstance(actual, list):
            return all(str(expected).lower() not in str(x).lower() for x in actual)
        return str(expected).lower() not in str(actual).lower()
    if operator == "regex":
        try:
            return bool(re.search(str(expected), str(actual), re.IGNORECASE))
        except re.error:
            return False
    if operator == "in":
        allowed = expected if isinstance(expected, list) else [expected]
        allowed_lower = {str(x).lower() for x in allowed}
        if isinstance(actual, list):
            return any(str(x).lower() in allowed_lower for x in actual)
        return str(actual).lower() in allowed_lower
    if operator in {"gt", "gte", "lt", "lte"}:
        try:
            a_num = float(actual)
            e_num = float(expected)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return False
        if operator == "gt":
            return a_num > e_num
        if operator == "gte":
            return a_num >= e_num
        if operator == "lt":
            return a_num < e_num
        return a_num <= e_num

    return False


def matches_filters(record_data: dict[str, Any], filter_config: dict[str, Any] | None) -> bool:
    """Return True if the record passes include and exclude filter rules."""
    if not filter_config:
        return True

    include_rules = filter_config.get("include") or []
    exclude_rules = filter_config.get("exclude") or []
    include_mode = str(filter_config.get("include_mode", "any")).lower()

    if include_rules:
        if include_mode == "all":
            if not all(_evaluate_rule(record_data, r) for r in include_rules):
                return False
        else:
            if not any(_evaluate_rule(record_data, r) for r in include_rules):
                return False

    if exclude_rules:
        if any(_evaluate_rule(record_data, r) for r in exclude_rules):
            return False

    return True


def assign_categories(
    record_data: dict[str, Any],
    *,
    default_categories: list[str] | None = None,
    category_rules: list[dict[str, Any]] | None = None,
) -> list[str]:
    """Compute deduplicated list of category names for a normalized record."""
    categories: list[str] = []
    seen_slugs: set[str] = set()

    def _add(name: str) -> None:
        cleaned = name.strip()
        if not cleaned:
            return
        sl = slugify(cleaned)
        if sl not in seen_slugs:
            seen_slugs.add(sl)
            categories.append(cleaned)

    for cat in default_categories or []:
        _add(str(cat))

    # Extract explicit category/categories fields from record data if present
    raw_cat = record_data.get("category")
    if isinstance(raw_cat, str) and raw_cat.strip():
        _add(raw_cat)
    elif isinstance(raw_cat, list):
        for item in raw_cat:
            if item:
                _add(str(item))

    raw_cats = record_data.get("categories")
    if isinstance(raw_cats, list):
        for item in raw_cats:
            if item:
                _add(str(item))

    for rule in category_rules or []:
        target_cat = str(rule.get("category", "")).strip()
        if target_cat and _evaluate_rule(record_data, rule):
            _add(target_cat)

    return categories
