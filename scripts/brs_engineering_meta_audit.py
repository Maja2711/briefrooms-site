"""Advisory review of a bounded Meta-RSI change on trusted main."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

SCOPE = ["scripts/brs_engineering_*.py", "scripts/brs_self_healing.py",
         "scripts/brs_independent_verifier.py", "scripts/brs_release_coordinator.py",
         "tests/test_brs_*.py", "docs/BRs_META_RSI_IMPLEMENTATION.md"]


def audit(base, head, diff, invoke):
    if not all(re.fullmatch("[0-9a-f]{40}", x) for x in (base, head)) or base == head:
        raise ValueError("Invalid revisions")
    if not diff.strip() or len(diff) > 90000:
        raise ValueError("Select a smaller nonempty Meta-RSI change")
    evidence = dict(base=base, head=head, diff=diff.decode("utf8"))
    report = invoke("meta_rsi", evidence)
    if (not isinstance(report, dict) or report.get("verdict") not in ("PASS", "FAIL")
            or not isinstance(report.get("findings"), list)
            or not all(isinstance(x, str) and x.strip() for x in report["findings"])
            or not isinstance(report.get("justification"), str)
            or not report["justification"].strip()
            or (report["verdict"] == "PASS" and report["findings"])):
        raise ValueError("Invalid advisory review")
    return dict(base=base, head=head, advisory_only=True,
                diff_sha256=hashlib.sha256(diff).hexdigest(),
                opinion=report["verdict"], findings=report["findings"],
                justification=report["justification"])


if __name__ == "__main__":
    from brs_engineering_dispatcher import gemini_patch_review
    base = sys.argv[1]
    if not re.fullmatch("[0-9a-f]{40}", base):
        raise SystemExit("Expected full base SHA")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    subprocess.run(["git", "merge-base", "--is-ancestor", base, head], check=True)
    diff = subprocess.check_output(["git", "diff", "--no-ext-diff", "--no-textconv",
                                    "--no-renames", base, head, "--", *SCOPE])
    result = audit(base, head, diff, gemini_patch_review)
    Path("meta-audit.json").write_text(json.dumps(result, indent=2), encoding="utf8")
