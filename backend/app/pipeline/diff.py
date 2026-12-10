from typing import Any


def compute_field_diff(
    previous: dict[str, Any] | None,
    current: dict[str, Any],
    *,
    volatile_fields: set[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """Compute field-level differences between two normalized record snapshots."""
    if previous is None:
        return {}

    ignored = volatile_fields or set()
    all_keys = (set(previous.keys()) | set(current.keys())) - ignored
    diff: dict[str, dict[str, Any]] = {}

    for key in sorted(all_keys):
        in_prev = key in previous
        in_curr = key in current
        old_val = previous.get(key)
        new_val = current.get(key)

        if not in_prev and in_curr:
            diff[key] = {"change": "added", "old": None, "new": new_val}
        elif in_prev and not in_curr:
            diff[key] = {"change": "removed", "old": old_val, "new": None}
        elif old_val != new_val:
            diff[key] = {"change": "modified", "old": old_val, "new": new_val}

    return diff
