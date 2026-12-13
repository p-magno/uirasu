"""DORA metrics from GitHub history (issue #14, ADR 0012).

The calculations are pure functions tested on synthetic releases, pull requests, bug issues, and
reverts; the GitHub reading is tested with recorded payloads and a fake HTTP getter.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

_SPEC = importlib.util.spec_from_file_location(
    "dora", Path(__file__).resolve().parents[2] / "scripts" / "dora.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
dora = importlib.util.module_from_spec(_SPEC)
sys.modules["dora"] = dora
_SPEC.loader.exec_module(dora)

pytestmark = pytest.mark.unit

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def at(days: float = 0, hours: float = 0) -> datetime:
    return T0 + timedelta(days=days, hours=hours)


def release(tag: str, day: float) -> Any:
    return dora.Release(tag=tag, commit_at=at(day), published_at=at(day, hours=1))


def pr(number: int, first_commit: float, merged: float) -> Any:
    return dora.PullRequest(number=number, first_commit_at=at(first_commit), merged_at=at(merged))


R1, R2 = release("v0.1.0", 10), release("v0.2.0", 20)
PULLS = (pr(1, 1, 2), pr(2, 5, 9), pr(3, 12, 15), pr(4, 21, 22))


def test_each_release_gets_the_changes_merged_since_the_previous_one() -> None:
    report = dora.compute([R2, R1], PULLS, bugs=(), reverts=(), now=at(30))
    first, second = report.releases
    assert (first.tag, first.changes, second.tag, second.changes) == ("v0.1.0", 2, "v0.2.0", 1)
    # Lead time = first commit of the change -> release published (DORA: commit to production).
    assert first.lead_times == (at(10, 1) - at(1), at(10, 1) - at(5))
    assert second.lead_times == (at(20, 1) - at(12),)
    assert report.unreleased_changes == 1  # #4 merged after the last release


def test_deployment_frequency_counts_releases_per_month() -> None:
    january = dora.Release(
        tag="v0.3.0",
        commit_at=datetime(2027, 1, 5, tzinfo=UTC),
        published_at=datetime(2027, 1, 5, tzinfo=UTC),
    )
    report = dora.compute([R1, R2, january], (), (), (), now=datetime(2027, 1, 31, tzinfo=UTC))
    assert report.releases_per_month == {"2026-12": 2, "2027-01": 1}


def test_lead_time_median_and_p90_over_every_released_change() -> None:
    report = dora.compute([R1, R2], PULLS, (), (), now=at(30))
    # 9d1h, 5d1h, 8d1h -> median 8d1h; p90 by nearest rank of 3 values -> the largest
    assert report.lead_time_median == timedelta(days=8, hours=1)
    assert report.lead_time_p90 == timedelta(days=9, hours=1)


def test_a_release_with_a_bug_or_revert_before_the_next_one_failed() -> None:
    bug = dora.Bug(number=7, opened_at=at(12), closed_at=at(13, hours=6))
    old_bug = dora.Bug(number=6, opened_at=at(8), closed_at=at(9))  # before any release
    revert = dora.Revert(sha="abc1234", at=at(25))
    report = dora.compute([R1, R2], PULLS, [bug, old_bug], [revert], now=at(30))
    first, second = report.releases
    assert first.failed
    assert first.restore_times == (timedelta(days=1, hours=6),)  # bug opened -> closed
    assert second.failed
    assert second.restore_times == (at(25) - at(20, 1),)  # live until the revert
    assert report.change_failure_rate == Fraction(1)
    assert report.time_to_restore_median == (timedelta(days=1, hours=6) + (at(25) - at(20, 1))) / 2


def test_an_open_bug_is_a_failure_not_yet_restored() -> None:
    bug = dora.Bug(number=7, opened_at=at(12), closed_at=None)
    report = dora.compute([R1, R2], PULLS, [bug], (), now=at(30))
    first, second = report.releases
    assert (first.failed, first.open_failures, first.restore_times) == (True, 1, ())
    assert not second.failed
    assert report.change_failure_rate == Fraction(1, 2)
    assert report.time_to_restore_median is None


def test_without_releases_nothing_is_measured() -> None:
    report = dora.compute((), PULLS, (), (), now=at(30))
    assert report.releases == ()
    assert report.unreleased_changes == 4
    assert (report.lead_time_median, report.change_failure_rate) == (None, None)
    assert "No release has been published yet" in dora.render_markdown(report)


def test_the_markdown_report_states_every_metric_and_its_definition() -> None:
    bug = dora.Bug(number=7, opened_at=at(12), closed_at=at(13))
    text = dora.render_markdown(dora.compute([R1, R2], PULLS, [bug], (), now=at(30)))
    for expected in (
        "# DORA metrics",
        "Deployment frequency",
        "| 2026-12 | 2 |",
        "Lead time for changes",
        "Change failure rate",
        "50%",
        "Time to restore",
        "1d 0h",
        "| v0.1.0 |",
        "## How each metric is computed",
    ):
        assert expected in text


@pytest.mark.parametrize(
    ("delta", "text"),
    [
        (timedelta(minutes=30), "0h 30m"),
        (timedelta(hours=5), "5h 0m"),
        (timedelta(days=2, hours=3), "2d 3h"),
    ],
)
def test_durations_are_written_for_people(delta: timedelta, text: str) -> None:
    assert dora.duration(delta) == text


class TestGitHubReading:
    """Recorded payloads through a fake getter: pagination, drafts, PR-shaped issues, reverts."""

    def getter(self, pages: dict[str, tuple[Any, str | None]]) -> Any:
        def get(url: str) -> tuple[Any, str | None]:
            return pages[url]

        return get

    def test_reads_every_page_and_keeps_only_published_releases(self) -> None:
        api = "https://api.github.com/repos/o/r"
        pages = {
            f"{api}/releases?per_page=100": (
                [
                    {
                        "tag_name": "v0.2.0",
                        "draft": False,
                        "prerelease": False,
                        "published_at": "2026-12-21T13:00:00Z",
                    },
                    {
                        "tag_name": "v0.3.0-rc1",
                        "draft": False,
                        "prerelease": True,
                        "published_at": "2026-12-22T13:00:00Z",
                    },
                ],
                f"{api}/releases?per_page=100&page=2",
            ),
            f"{api}/releases?per_page=100&page=2": (
                [{"tag_name": "v0.1.0", "draft": True, "prerelease": False, "published_at": None}],
                None,
            ),
            f"{api}/commits/v0.2.0": (
                {"commit": {"committer": {"date": "2026-12-21T12:00:00Z"}}},
                None,
            ),
        }
        releases = dora.read_releases(self.getter(pages), api)
        assert releases == [
            dora.Release(
                tag="v0.2.0",
                commit_at=datetime(2026, 12, 21, 12, tzinfo=UTC),
                published_at=datetime(2026, 12, 21, 13, tzinfo=UTC),
            )
        ]

    def test_reads_merged_pulls_with_their_first_commit(self) -> None:
        api = "https://api.github.com/repos/o/r"
        pages = {
            f"{api}/pulls?state=closed&base=main&per_page=100": (
                [
                    {"number": 5, "merged_at": "2026-12-02T12:00:00Z"},
                    {"number": 6, "merged_at": None},  # closed without merging
                ],
                None,
            ),
            f"{api}/pulls/5/commits?per_page=100": (
                [
                    {"commit": {"author": {"date": "2026-12-01T15:00:00Z"}}},
                    {"commit": {"author": {"date": "2026-12-01T10:00:00Z"}}},
                ],
                None,
            ),
        }
        assert dora.read_pulls(self.getter(pages), api) == [
            dora.PullRequest(
                number=5,
                first_commit_at=datetime(2026, 12, 1, 10, tzinfo=UTC),
                merged_at=datetime(2026, 12, 2, 12, tzinfo=UTC),
            )
        ]

    def test_reads_bug_issues_and_revert_commits(self) -> None:
        api = "https://api.github.com/repos/o/r"
        pages = {
            f"{api}/issues?state=all&labels=bug&per_page=100": (
                [
                    {"number": 7, "created_at": "2026-12-12T12:00:00Z", "closed_at": None},
                    {
                        "number": 8,
                        "created_at": "2026-12-12T12:00:00Z",
                        "closed_at": "2026-12-13T12:00:00Z",
                        "pull_request": {},
                    },
                ],
                None,
            ),
            f"{api}/commits?sha=main&per_page=100": (
                [
                    {
                        "sha": "abc1234ff",
                        "commit": {
                            "message": 'Revert "feat: x" (#9)',
                            "committer": {"date": "2026-12-14T12:00:00Z"},
                        },
                    },
                    {
                        "sha": "def5678ff",
                        "commit": {
                            "message": "revert(engine): undo y (#10)",
                            "committer": {"date": "2026-12-15T12:00:00Z"},
                        },
                    },
                    {
                        "sha": "0123456ff",
                        "commit": {
                            "message": "fix(engine): z (#11)",
                            "committer": {"date": "2026-12-16T12:00:00Z"},
                        },
                    },
                ],
                None,
            ),
        }
        get = self.getter(pages)
        assert dora.read_bugs(get, api) == [
            dora.Bug(number=7, opened_at=datetime(2026, 12, 12, 12, tzinfo=UTC), closed_at=None)
        ]
        assert [r.sha for r in dora.read_reverts(get, api)] == ["abc1234", "def5678"]

    def test_the_next_page_comes_from_the_link_header(self) -> None:
        link = (
            '<https://api.github.com/x?page=2>; rel="next", '
            '<https://api.github.com/x?page=9>; rel="last"'
        )
        assert dora.next_link(link) == "https://api.github.com/x?page=2"
        assert dora.next_link('<https://api.github.com/x?page=1>; rel="prev"') is None
        assert dora.next_link(None) is None


def test_main_writes_both_reports_and_the_run_summary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")

    def collect(_: str) -> Any:
        return [R1], list(PULLS[:2]), [], []

    monkeypatch.setattr(dora, "collect", collect)
    assert dora.main(now=at(30)) == 0
    report = json.loads((tmp_path / "dora-report.json").read_text(encoding="utf-8"))
    assert report["releases"][0]["tag"] == "v0.1.0"
    assert report["deployments_per_month"] == {"2026-12": 1}
    assert "# DORA metrics" in (tmp_path / "dora-report.md").read_text(encoding="utf-8")
    assert "# DORA metrics" in summary.read_text(encoding="utf-8")


def test_main_needs_the_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    with pytest.raises(SystemExit, match="GITHUB_REPOSITORY"):
        dora.main()


@given(
    commits=st.lists(st.integers(min_value=0, max_value=1000), min_size=1, max_size=20),
    gap=st.integers(min_value=0, max_value=100),
)
def test_lead_times_are_never_negative_and_failure_rate_is_a_fraction(
    commits: list[int], gap: int
) -> None:
    pulls = [pr(i, c, c + gap / 10) for i, c in enumerate(commits)]
    last = max(commits) + gap / 10
    releases = [release("v1", last), release("v2", last + 1)]
    bugs = [dora.Bug(number=1, opened_at=at(last + 0.5), closed_at=None)]
    report = dora.compute(releases, pulls, bugs, (), now=at(last + 5))
    assert all(t >= timedelta(0) for r in report.releases for t in r.lead_times)
    assert sum(r.changes for r in report.releases) == len(pulls)
    assert report.change_failure_rate is not None
    assert 0 <= report.change_failure_rate <= 1


def test_failure_windows_follow_publication_and_their_edges() -> None:
    # A bug opened after the next tag's commit but before its publication belongs to the release
    # that was still the latest one published; a bug at the publication instant belongs to it.
    at_publication = dora.Bug(number=1, opened_at=R2.published_at, closed_at=None)
    before_publication = dora.Bug(number=2, opened_at=at(20, hours=0.5), closed_at=None)
    report = dora.compute([R1, R2], PULLS, [at_publication, before_publication], (), now=at(30))
    first, second = report.releases
    assert (first.failed, first.open_failures) == (True, 1)
    assert (second.failed, second.open_failures) == (True, 1)


def test_releases_published_out_of_order_never_share_a_signal() -> None:
    hotfix = dora.Release(tag="v0.1.1", commit_at=at(9), published_at=at(25))  # tagged earlier
    revert = dora.Revert(sha="abc1234", at=at(26))
    report = dora.compute([R1, R2, hotfix], PULLS, (), [revert], now=at(30))
    failed = [s.tag for s in report.releases if s.failed]
    assert failed == ["v0.1.1"]  # the latest published when the revert landed


def test_a_tag_name_is_encoded_in_the_url() -> None:
    api = "https://api.github.com/repos/o/r"
    asked: list[str] = []

    def get(url: str) -> tuple[Any, str | None]:
        asked.append(url)
        if "releases" in url:
            return [
                {
                    "tag_name": "v1 #2",
                    "draft": False,
                    "prerelease": False,
                    "published_at": "2026-12-21T13:00:00Z",
                }
            ], None
        return {"commit": {"committer": {"date": "2026-12-21T12:00:00Z"}}}, None

    dora.read_releases(get, api)
    assert asked[-1] == f"{api}/commits/v1%20%232"
