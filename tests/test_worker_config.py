"""Verify the Workers Builds configuration without deploying to Cloudflare."""
import json
from pathlib import Path


def test_wrangler_supports_isolated_branch_previews():
    path = Path(__file__).resolve().parents[1] / "wrangler.jsonc"
    # This JSONC file uses only full-line comments.
    config = json.loads("\n".join(
        line for line in path.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("//")
    ))

    # Cloudflare's `wrangler preview` rejects missing/non-object preview config.
    assert isinstance(config.get("previews"), dict)
    # Preview assets are uploaded from the branch using the top-level binding.
    assert config["assets"]["binding"] == "ASSETS"
    assert "assets" not in config["previews"]
    assert "routes" not in config["previews"]
    assert "routes" in config  # production domain stays at the top level
