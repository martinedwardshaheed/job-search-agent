"""tools/update.py: the copy updates itself by fast-forward only, can be rolled back,
and an onboarded candidate is caught up on changes that need something from them.
Every git test runs on throwaway repositories: a bare 'origin', the maintainer's
clone that publishes, and the candidate's clone that updates."""
import json
import subprocess
import sys

import pytest
import yaml

from conftest import REPO, write_variant

sys.path.insert(0, str(REPO / "tools"))
import update  # noqa: E402
import sync_codex  # noqa: E402


def sh(cwd, *args):
    r = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "init.defaultBranch=main", *args],
                       cwd=cwd, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def commit(repo, files, msg):
    for name, text in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", msg)
    return sh(repo, "rev-parse", "HEAD")


@pytest.fixture
def repos(tmp_path):
    origin = tmp_path / "origin.git"
    sh(tmp_path, "init", "-q", "--bare", str(origin))
    pub = tmp_path / "pub"
    sh(tmp_path, "clone", "-q", str(origin), str(pub))
    commit(pub, {"README.md": "v1\n", "tools/requirements.txt": "pyyaml\n"}, "First version")
    sh(pub, "push", "-q", "-u", "origin", "HEAD:main")
    mine = tmp_path / "mine"
    sh(tmp_path, "clone", "-q", "-b", "main", str(origin), str(mine))
    return pub, mine


def publish(pub, files, msg):
    head = commit(pub, files, msg)
    sh(pub, "push", "-q", "origin", "HEAD:main")
    return head


def guard(cand, value):
    g = yaml.safe_load((REPO / "templates" / "guardrails.template.yaml").read_text(encoding="utf-8"))
    if value is None:
        g.pop("updates")
    else:
        g["updates"] = value
    (cand / "guardrails.yaml").write_text(yaml.safe_dump(g), encoding="utf-8")


def head(repo):
    return sh(repo, "rev-parse", "HEAD")


# ---- updating --------------------------------------------------------------------------

def test_auto_fast_forwards_and_says_what_else_to_do(repos, cand):
    pub, mine = repos
    new = publish(pub, {"tools/requirements.txt": "pyyaml\npypdf\n", "AGENTS.md": "rules v2\n"},
                  "Fit check before every application")
    out = "\n".join(update.start(cand, repo=mine))
    assert head(mine) == new
    assert "UPDATED" in out and "Fit check before every application" in out
    assert "pip install -r tools/requirements.txt" in out and "RE-READ AGENTS.md" in out
    log = [json.loads(x) for x in (cand / "state" / "updates.jsonl").read_text().splitlines()]
    assert log[-1]["event"] == "update" and log[-1]["to"] == new


def test_template_default_is_auto(cand):
    guard(cand, "auto")
    assert update.mode(cand) == "auto"
    assert update.mode(cand.parent / "nobody") == "auto"


def test_ask_offers_and_changes_nothing(repos, cand):
    pub, mine = repos
    before = head(mine)
    publish(pub, {"README.md": "v2\n"}, "Clearer README")
    guard(cand, "ask")
    out = "\n".join(update.start(cand, repo=mine))
    assert "UPDATE AVAILABLE: 1 change" in out and "Clearer README" in out
    assert head(mine) == before


def test_off_does_not_even_look(repos, cand, monkeypatch):
    pub, mine = repos
    publish(pub, {"README.md": "v2\n"}, "x")
    guard(cand, "off")
    monkeypatch.setattr(update, "status", lambda *a, **k: pytest.fail("fetched with updates off"))
    assert "UPDATES OFF" in "\n".join(update.start(cand, repo=mine))


def test_local_commits_are_never_overwritten(repos, cand):
    pub, mine = repos
    publish(pub, {"README.md": "v2\n"}, "upstream")
    mine_head = commit(mine, {"notes.md": "mine\n"}, "local work")
    out = "\n".join(update.start(cand, repo=mine))
    assert "UPDATE SKIPPED" in out and "local commit" in out
    assert head(mine) == mine_head


def test_a_clashing_local_edit_is_kept_and_the_session_carries_on(repos, cand):
    pub, mine = repos
    before = head(mine)
    publish(pub, {"README.md": "v2\n"}, "upstream")
    (mine / "README.md").write_text("my own edit\n", encoding="utf-8")
    out = "\n".join(update.start(cand, repo=mine))
    assert "UPDATE SKIPPED" in out and head(mine) == before
    assert (mine / "README.md").read_text(encoding="utf-8") == "my own edit\n"
    assert "NOT ONBOARDED" not in out and "CATCH-UP" in out     # the rest of start still runs


def test_no_update_mid_application(repos, cand):
    pub, mine = repos
    before = head(mine)
    publish(pub, {"README.md": "v2\n"}, "upstream")
    att = cand / "applications" / "attempts"
    att.mkdir(parents=True)
    (att / "a.json").write_text(json.dumps({"company": "Acme", "role_title": "PMO", "state": "reserved"}))
    out = "\n".join(update.start(cand, repo=mine))
    assert "UPDATE DEFERRED" in out and head(mine) == before


def test_not_a_clone_or_offline_carries_on(tmp_path, cand):
    plain = tmp_path / "zip"
    plain.mkdir()
    out = "\n".join(update.start(cand, repo=plain))
    assert "UPDATE CHECK SKIPPED" in out and "not a git clone" in out


def test_rollback_restores_and_holds_until_apply(repos, cand):
    pub, mine = repos
    before = head(mine)
    new = publish(pub, {"README.md": "v2\n"}, "upstream")
    update.start(cand, repo=mine)
    ok, lines = update.rollback(cand, repo=mine)
    assert ok and head(mine) == before
    out = "\n".join(update.start(cand, repo=mine))
    assert "UPDATES HELD" in out and head(mine) == before        # the next session doesn't undo the rollback
    ok, _ = update.apply(cand, repo=mine)
    assert ok and head(mine) == new and update.held(cand) is None


def test_rollback_refuses_without_a_recorded_update_or_over_local_edits(repos, cand):
    pub, mine = repos
    assert update.rollback(cand, repo=mine)[0] is False
    publish(pub, {"README.md": "v2\n"}, "upstream")
    update.start(cand, repo=mine)
    (mine / "README.md").write_text("edited\n", encoding="utf-8")
    ok, lines = update.rollback(cand, repo=mine)
    assert not ok and "local edits" in lines[0]


# ---- catch-up for a candidate who onboarded before a change ------------------------------

def ids(cand):
    return [s["id"] for s, _, until in update.pending(cand) if not until]


def test_not_onboarded_gets_onboarding_not_catch_up(repos, tmp_path):
    out = "\n".join(update.start(tmp_path / "new", repo=repos[1]))
    assert "NOT ONBOARDED" in out and "CATCH-UP" not in out


def test_an_onboarded_candidate_without_a_cv_audit_is_asked_for_one(cand):
    assert ids(cand) == ["cv-audit"]
    out = "\n".join(update.describe_pending(update.pending(cand)))
    assert "#20" in out and "needs the candidate" in out and "onboard" in out


def test_a_ready_audit_clears_the_step(cand, monkeypatch):
    import cv_audit
    (cand / "cv" / "audit.yaml").write_text("cv: x\n", encoding="utf-8")
    assert ids(cand) == ["cv-audit"]                              # present but not READY
    monkeypatch.setattr(cv_audit, "evaluate", lambda c, f: (cv_audit.READY, [], {}, []))
    assert ids(cand) == []


def test_guardrails_from_before_the_setting_ask_once(cand):
    guard(cand, None)
    assert "updates-setting" in ids(cand)
    guard(cand, "ask")
    assert "updates-setting" not in ids(cand)


def test_variants_without_citations_are_caught_up(cand, profile):
    write_variant(cand, "old_style", {"market": "gulf", "title_line": "PMO Analyst",
                                      "summary": "Expert programme leader with ten years in banking."})
    pend = {s["id"]: r for s, r, _ in update.pending(cand)}
    assert "cv-claims" in pend and "old_style.yaml" in pend["cv-claims"]
    assert "example_variant" not in pend["cv-claims"]          # the cited sample is clean


def test_snooze_moves_a_step_out_of_today(cand):
    until = update.snooze(cand, "cv-audit", 3)
    assert ids(cand) == []
    out = "\n".join(update.describe_pending(update.pending(cand)))
    assert f"snoozed until {until}: cv-audit" in out
    later = update.pending(cand, today="2999-01-01")
    assert [s["id"] for s, _, u in later if not u] == ["cv-audit"]


def test_cli_start_never_fails_the_session(cand):
    r = subprocess.run([sys.executable, str(REPO / "tools" / "update.py"), "pending", str(cand)],
                       capture_output=True, text=True, cwd=REPO)
    assert r.returncode == 0 and "cv-audit" in r.stdout


# ---- models: the right tier per task, in both tools -----------------------------------------

HEAVY = {"cv-tailor", "application-agent", "outreach-agent", "interview-coach"}
LIGHT = {"job-scout", "pipeline-analyst", "career-coach", "market-researcher"}


def test_each_agent_is_pinned_to_its_tier():
    seen = {}
    for md in (REPO / ".claude" / "agents").glob("*.md"):
        fm, _ = sync_codex.split_frontmatter(md.read_text(encoding="utf-8"))
        seen[fm["name"]] = fm.get("model")
    assert seen == {**{a: "opus" for a in HEAVY}, **{a: "sonnet" for a in LIGHT}}


def test_codex_agents_get_the_matching_reasoning_effort():
    for path, text in sync_codex.build().items():
        if path.suffix != ".toml":
            continue
        effort = "high" if path.stem in HEAVY else "medium"
        assert f'model_reasoning_effort = "{effort}"' in text, path.name
        assert "\nmodel =" not in text      # the Codex model itself stays the candidate's default


def test_an_unknown_model_is_refused_by_the_sync(tmp_path, monkeypatch):
    (tmp_path / "x.md").write_text("---\nname: x\ndescription: d\nmodel: gpt-4\n---\nbody\n", encoding="utf-8")
    monkeypatch.setattr(sync_codex, "CLAUDE_AGENTS", tmp_path)
    with pytest.raises(ValueError, match="model must be one of"):
        sync_codex.build()


# ---- review of 49de5da: rollback never overwrites local files; no version change mid-application;
# ---- `apply` without a candidate argument

def test_rollback_refuses_to_overwrite_an_untracked_file_at_a_restored_path(repos, cand):
    pub, mine = repos
    commit(pub, {"retired.txt": "old tracked content\n"}, "v1b")
    sh(pub, "push", "-q", "origin", "HEAD:main")
    update.apply(cand, repo=mine)
    sh(pub, "rm", "-q", "retired.txt")
    sh(pub, "-c", "user.name=t", "commit", "-q", "-m", "retire it")
    sh(pub, "push", "-q", "origin", "HEAD:main")
    update.start(cand, repo=mine)
    (mine / "retired.txt").write_text("MY NEW LOCAL NOTES\n", encoding="utf-8")
    at = head(mine)
    ok, lines = update.rollback(cand, repo=mine)
    assert not ok and "retired.txt" in lines[0]
    assert (mine / "retired.txt").read_text(encoding="utf-8") == "MY NEW LOCAL NOTES\n"
    assert head(mine) == at and update.held(cand) is None


def test_rollback_refuses_to_overwrite_an_ignored_file_at_a_restored_path(repos, cand):
    pub, mine = repos
    commit(pub, {"notes.txt": "tracked\n"}, "v1b")
    sh(pub, "push", "-q", "origin", "HEAD:main")
    update.apply(cand, repo=mine)
    sh(pub, "rm", "-q", "notes.txt")
    commit(pub, {".gitignore": "notes.txt\n"}, "stop tracking notes")
    sh(pub, "push", "-q", "origin", "HEAD:main")
    update.start(cand, repo=mine)
    (mine / "notes.txt").write_text("mine, ignored\n", encoding="utf-8")
    at = head(mine)
    ok, _ = update.rollback(cand, repo=mine)
    assert not ok and head(mine) == at
    assert (mine / "notes.txt").read_text(encoding="utf-8") == "mine, ignored\n"


@pytest.mark.parametrize("state", ["reserved", "submitting"])
def test_apply_and_rollback_wait_for_a_live_application(repos, cand, state):
    pub, mine = repos
    publish(pub, {"README.md": "v2\n"}, "first")
    update.start(cand, repo=mine)                                  # an update to roll back
    publish(pub, {"README.md": "v3\n"}, "second")
    att = cand / "applications" / "attempts"
    att.mkdir(parents=True)
    (att / "live.json").write_text(json.dumps({"company": "Acme", "role_title": "PMO", "state": state}))
    log = (cand / "state" / "updates.jsonl").read_text(encoding="utf-8")
    at = head(mine)
    ok, lines = update.apply(cand, repo=mine)
    assert not ok and "DEFERRED" in lines[0] and head(mine) == at
    ok, lines = update.rollback(cand, repo=mine)
    assert not ok and "ROLLBACK REFUSED" in lines[0] and head(mine) == at
    assert (cand / "state" / "updates.jsonl").read_text(encoding="utf-8") == log
    assert update.held(cand) is None


def test_cli_apply_without_a_candidate(repos, monkeypatch, capsys):
    pub, mine = repos
    monkeypatch.setattr(update, "REPO", mine)
    assert update.main(["apply"]) == 0
    assert "UP TO DATE" in capsys.readouterr().out
    new = publish(pub, {"README.md": "v2\n"}, "upstream")
    assert update.main(["apply"]) == 0
    assert "UPDATED" in capsys.readouterr().out and head(mine) == new


def test_cli_apply_without_a_candidate_still_waits_for_its_live_application(repos, monkeypatch):
    pub, mine = repos
    publish(pub, {"README.md": "v2\n"}, "upstream")
    att = mine / "candidate" / "applications" / "attempts"
    att.mkdir(parents=True)
    (att / "live.json").write_text(json.dumps({"company": "Acme", "role_title": "PMO", "state": "submitting"}))
    monkeypatch.setattr(update, "REPO", mine)
    at = head(mine)
    assert update.main(["apply"]) == 1 and head(mine) == at
