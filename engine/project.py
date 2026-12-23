"""Project readiness signals from reported metadata only; stdlib-only for the site builder."""

def project_signals(item):
    """Only reported metadata; a README or license is not proof of reproducibility."""
    b = item.get("biblio") or {}
    if not (b.get("github") or b.get("hf")):
        return None
    refs = b.get("papers") or {}
    return {"host": "GitHub" if b.get("github") else "Hugging Face", "project": b.get("github") or b.get("hf"),
            "license": b.get("license"), "last_updated": b.get("pushed"),
            "revision": b.get("observed_revision") or b.get("revision"),
            "revision_kind": b.get("revision_kind"),
            "documentation": item.get("read_depth") in ("readme", "card"),
            "paper_references": len(refs.get("arxiv") or []) + len(refs.get("doi") or []),
            "access": b.get("access"), "open_issues": b.get("open_issues"),
            "default_branch": b.get("default_branch")}


