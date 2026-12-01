"""Guards the build/deploy job split in refresh.yml (see the comment above its jobs: key)."""

from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "refresh.yml"


def _uses(job):
    return [s.get("uses", "").split("@")[0] for s in job["steps"]]


def test_cache_save_never_shares_a_job_with_deploy():
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"].values()
    saving = [j for j in jobs if "actions/cache/save" in _uses(j)]
    deploying = [j for j in jobs if "actions/deploy-pages" in _uses(j)]
    assert saving and deploying
    assert not any(j in deploying for j in saving)
