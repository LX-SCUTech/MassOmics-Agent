"""Format the executed design records used by the optional biology branch."""


def design_records(facts):
    """Keep each executed comparison and its own sample count together."""
    models = {}
    for index, model in enumerate(facts.get("models", [])):
        if model.get("owner"):
            models.setdefault(model["owner"], []).append((index, model))

    for index, call in enumerate(facts.get("calls", [])):
        owner = call.get("id")
        if not owner:
            continue
        groups = call.get("groups") or []
        contrast = call.get("contrast_id")
        parts = []
        sources = [f"report_facts.json#/calls/{index}"]
        if groups:
            parts.append(("比较组 " if contrast else "分组 ") + " / ".join(groups))
        linked = models.get(owner, [])
        if len(linked) == 1:
            pos, model = linked[0]
            count = model.get("n_samples")
            if (model.get("scores") and type(count) is int and count > 0
                    and model.get("contrast_id") == contrast
                    and set(model.get("groups") or []) == set(groups)):
                parts.append(f"样本数 {count}")
                sources.append(f"report_facts.json#/models/{pos}")
        if parts:
            method = call.get("method") or call.get("tool")
            if method:
                parts.insert(0, method)
            yield {"owner": owner, "contrast_id": contrast, "groups": groups,
                   "text": "；".join(parts), "source": ", ".join(sources)}
