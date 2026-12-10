from typing import Any


def validate_normalized_record(
    normalized: dict[str, Any],
    *,
    field_mappings: dict[str, Any],
    identity_config: dict[str, Any],
    coercion_errors: list[str],
) -> list[str]:
    """Validate required fields, identity availability, and type coercion errors."""
    errors = list(coercion_errors)

    # Title is required for meaningful records and RSS generation
    title = normalized.get("title")
    if not isinstance(title, str) or not title.strip():
        errors.append("Required field 'title' is missing or empty")

    # Enforce per-field required flags
    for field_name, spec in field_mappings.items():
        if isinstance(spec, dict) and spec.get("required"):
            val = normalized.get(field_name)
            if val is None or (isinstance(val, str) and not val.strip()) or (
                isinstance(val, list) and len(val) == 0
            ):
                errors.append(f"Required field '{field_name}' is missing or empty")

    # Validate identity fields are present
    strategy = str(identity_config.get("strategy", "field")).lower()
    if strategy == "field":
        id_field = str(identity_config.get("field", "id"))
        if not normalized.get(id_field):
            errors.append(f"Identity field '{id_field}' is missing or empty")
    elif strategy == "url":
        url_field = str(identity_config.get("field", "url"))
        if not normalized.get(url_field):
            errors.append(f"Identity URL field '{url_field}' is missing or empty")
    elif strategy == "composite":
        fields = identity_config.get("fields") or []
        for f in fields:
            if not normalized.get(str(f)):
                errors.append(f"Composite identity field '{f}' is missing or empty")

    return errors
