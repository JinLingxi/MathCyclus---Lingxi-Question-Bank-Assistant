"""Group only permutations of the same comma-separated chapter labels."""


def chapter_groups(labels, selected="", *, merge=True):
    groups = {}
    for label in labels:
        parts = tuple(part.strip() for part in label.replace(",", "，").split("，"))
        key = tuple(sorted(parts)) if merge and len(parts) > 1 and all(parts) else (label,)
        groups.setdefault(key, []).append(label)
    # Keep the selected spelling across reruns and switches to exact matching.
    return {selected if selected in values else values[0]: tuple(values) if len(values) > 1 else ()
            for values in groups.values()}
