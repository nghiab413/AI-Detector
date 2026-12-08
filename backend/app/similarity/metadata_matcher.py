"""Metadata and tag overlap computation for reviewer context (never inflates score)."""

_META_KEYS: tuple[str, ...] = ("author", "title", "keywords", "subject", "creator", "producer")


def compute_metadata_overlap(
    source_meta: dict[str, object] | None,
    target_meta: dict[str, object] | None,
    *,
    source_tags: set[str],
    target_tags: set[str],
    same_campaign: bool,
    same_folder: bool,
) -> dict[str, object]:
    """Identify matching metadata keys & shared tags without inflating content similarity."""
    s_meta = source_meta or {}
    t_meta = target_meta or {}
    overlapping_fields: list[str] = []
    for key in _META_KEYS:
        s_val = str(s_meta.get(key) or "").strip().lower()
        t_val = str(t_meta.get(key) or "").strip().lower()
        if s_val and t_val and s_val == t_val:
            overlapping_fields.append(key)

    shared_tags = sorted(source_tags & target_tags)
    return {
        "shared_tags": shared_tags,
        "metadata_overlap": overlapping_fields,
        "same_campaign": same_campaign,
        "same_folder": same_folder,
    }
