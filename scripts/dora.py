"""DORA metrics computed from GitHub (issue #14, ADR 0012).

Reads the repository's GitHub Releases, merged pull requests, ``bug`` issues, and revert commits,
and writes ``dora-report.md`` and ``dora-report.json`` in the current directory (fixed paths on
purpose, so the script never writes to a path taken from its input), plus the Markdown to the run
summary when ``GITHUB_STEP_SUMMARY`` is set. Until the documentation site exists (#12), the monthly
workflow keeps the report as an artifact; afterwards the site build runs this script and publishes
the page (ADR 0012, publishing path k3).

How each metric is computed (also written at the end of the report):

- **Deployment frequency:** a deployment is a published, non-draft, non-prerelease GitHub Release;
  the report counts them per calendar month (UTC).
- **Lead time for changes:** each merged pull request belongs to the first release whose tagged
  commit came after its merge (``main`` is linear: every merge is squashed). Its lead time is
  from its first commit to that release's publication, "from commit to production".
- **Change failure rate:** a release failed when, while it was the latest published release (from
  its publication to the next publication, or now), a ``bug`` issue was opened or a revert commit
  landed on ``main``. The rate is failed releases over all releases.
- **Time to restore:** for each failure signal of a failed release, the time until it was undone:
  a bug issue from opened to closed, a revert from the release's publication to the revert (each
  signal counts once). Open bugs are failures not yet restored and are listed apart. Pull requests
  opened by bots (Dependabot) count as changes like any other.

Usage (the workflow passes the repository and its read-only token through the environment):
``GITHUB_REPOSITORY=owner/name GITHUB_TOKEN=… python scripts/dora.py``.
"""

from __future__ import annotations

import json
import math
import os
import statistics
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any
from urllib.parse import quote

API_ROOT = "https://api.github.com"
REPORT_MD = Path("dora-report.md")
REPORT_JSON = Path("dora-report.json")

Getter = Callable[[str], tuple[Any, str | None]]


@dataclass(frozen=True)
class Release:
    tag: str
    commit_at: datetime
    published_at: datetime


@dataclass(frozen=True)
class PullRequest:
    number: int
    first_commit_at: datetime
    merged_at: datetime


@dataclass(frozen=True)
class Bug:
    number: int
    opened_at: datetime
    closed_at: datetime | None


@dataclass(frozen=True)
class Revert:
    sha: str
    at: datetime


@dataclass(frozen=True)
class ReleaseStats:
    tag: str
    published_at: datetime
    changes: int
    lead_times: tuple[timedelta, ...]
    failed: bool
    restore_times: tuple[timedelta, ...]
    open_failures: int


@dataclass(frozen=True)
class Report:
    generated_at: datetime
    releases: tuple[ReleaseStats, ...]
    releases_per_month: dict[str, int]
    unreleased_changes: int
    lead_time_median: timedelta | None
    lead_time_p90: timedelta | None
    change_failure_rate: Fraction | None
    time_to_restore_median: timedelta | None


# ------------------------------------------------------------------------------- calculations


def _nearest_rank(values: Sequence[timedelta], share: float) -> timedelta:
    ordered = sorted(values)
    return ordered[max(1, math.ceil(share * len(ordered))) - 1]


def compute(
    releases: Iterable[Release],
    pulls: Iterable[PullRequest],
    bugs: Iterable[Bug],
    reverts: Iterable[Revert],
    *,
    now: datetime,
) -> Report:
    """The four DORA metrics; see the module docstring for each definition."""
    ordered = sorted(releases, key=lambda r: r.commit_at)
    # Failure windows follow publication order, so two releases never share a bug or a revert,
    # even when they were published out of order.
    published = sorted(ordered, key=lambda r: r.published_at)
    window_end = {
        r.tag: published[i + 1].published_at if i + 1 < len(published) else now
        for i, r in enumerate(published)
    }
    merged = sorted(pulls, key=lambda p: p.number)
    bug_list, revert_list = list(bugs), list(reverts)
    stats = []
    previous: datetime | None = None
    for release in ordered:
        included = [
            p
            for p in merged
            if p.merged_at <= release.commit_at and (previous is None or p.merged_at > previous)
        ]
        previous = release.commit_at
        end = window_end[release.tag]
        found = [b for b in bug_list if release.published_at <= b.opened_at < end]
        undone = [r for r in revert_list if release.published_at <= r.at < end]
        restores = [b.closed_at - b.opened_at for b in found if b.closed_at is not None]
        restores += [r.at - release.published_at for r in undone]
        stats.append(
            ReleaseStats(
                tag=release.tag,
                published_at=release.published_at,
                changes=len(included),
                lead_times=tuple(release.published_at - p.first_commit_at for p in included),
                failed=bool(found or undone),
                restore_times=tuple(restores),
                open_failures=sum(1 for b in found if b.closed_at is None),
            )
        )
    last = ordered[-1].commit_at if ordered else None
    leads = [t for s in stats for t in s.lead_times]
    restores_all = [t for s in stats for t in s.restore_times]
    per_month = Counter(r.published_at.astimezone(UTC).strftime("%Y-%m") for r in ordered)
    return Report(
        generated_at=now,
        releases=tuple(stats),
        releases_per_month=dict(sorted(per_month.items())),
        unreleased_changes=sum(1 for p in merged if last is None or p.merged_at > last),
        lead_time_median=statistics.median(leads) if leads else None,
        lead_time_p90=_nearest_rank(leads, 0.9) if leads else None,
        change_failure_rate=(
            Fraction(sum(1 for s in stats if s.failed), len(stats)) if stats else None
        ),
        time_to_restore_median=statistics.median(restores_all) if restores_all else None,
    )


# ------------------------------------------------------------------------------------ report


def duration(delta: timedelta) -> str:
    """``2d 3h`` for a day or more, ``5h 0m`` below a day."""
    minutes = int(delta.total_seconds() // 60)
    days, rest = divmod(minutes, 24 * 60)
    hours, mins = divmod(rest, 60)
    return f"{days}d {hours}h" if days else f"{hours}h {mins}m"


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


def _or_dash(delta: timedelta | None) -> str:
    return "-" if delta is None else duration(delta)


DEFINITIONS = """## How each metric is computed

- **Deployment frequency:** a deployment is a published, non-draft, non-prerelease GitHub Release,
  counted per calendar month (UTC).
- **Lead time for changes:** each merged pull request belongs to the first release whose tagged
  commit came after its merge; its lead time runs from its first commit to that release's
  publication. The median and the 90th percentile (nearest rank) cover every released change,
  bot pull requests (Dependabot) included.
- **Change failure rate:** a release failed when, while it was the latest published release, a
  `bug` issue was opened or a revert landed on `main`.
- **Time to restore:** for each failure, a bug issue from opened to closed, or a revert from the
  release's publication to the revert. Open bugs are failures not yet restored.
"""


def render_markdown(report: Report) -> str:
    """The report page: the four metrics, deployments per month, each release, the definitions."""
    when = report.generated_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M")
    lines = [
        "# DORA metrics",
        "",
        f"Computed from GitHub on {when} UTC (ADR 0012). "
        "A deployment is a published GitHub Release.",
        "",
    ]
    if not report.releases:
        lines += [
            f"No release has been published yet; {report.unreleased_changes} merged changes are "
            "waiting for the first one.",
            "",
            DEFINITIONS,
        ]
        return "\n".join(lines)
    leads = sum(len(s.lead_times) for s in report.releases)
    failed = sum(1 for s in report.releases if s.failed)
    restored = sum(len(s.restore_times) for s in report.releases)
    still_open = sum(s.open_failures for s in report.releases)
    rate = report.change_failure_rate or Fraction(0)
    lines += [
        "| Metric | Value |",
        "| --- | --- |",
        f"| Deployment frequency | {_count(len(report.releases), 'release')} (per month below) |",
        f"| Lead time for changes | median {_or_dash(report.lead_time_median)}, "
        f"90th percentile {_or_dash(report.lead_time_p90)}, over {leads} changes |",
        f"| Change failure rate | {float(rate) * 100:.0f}% ({failed} of "
        f"{_count(len(report.releases), 'release')}) |",
        f"| Time to restore | median {_or_dash(report.time_to_restore_median)} over {restored} "
        f"restorations ({still_open} still open) |",
        "",
        "## Deployments per month",
        "",
        "| Month | Releases |",
        "| --- | --- |",
        *(f"| {month} | {count} |" for month, count in report.releases_per_month.items()),
        "",
        "## Releases",
        "",
        "| Release | Published (UTC) | Changes | Lead time (median) | Failed "
        "| Restored in (median) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for s in report.releases:
        lead = statistics.median(s.lead_times) if s.lead_times else None
        restore = statistics.median(s.restore_times) if s.restore_times else None
        published = s.published_at.astimezone(UTC).strftime("%Y-%m-%d")
        lines.append(
            f"| {s.tag} | {published} | {s.changes} | {_or_dash(lead)} | "
            f"{'yes' if s.failed else 'no'} | {_or_dash(restore)} |"
        )
    lines += [
        "",
        f"Changes merged after the last release: {report.unreleased_changes}.",
        "",
        DEFINITIONS,
    ]
    return "\n".join(lines)


def report_json(report: Report) -> dict[str, Any]:
    def seconds(delta: timedelta | None) -> float | None:
        return None if delta is None else delta.total_seconds()

    return {
        "generated_at": report.generated_at.isoformat(),
        "deployments_per_month": report.releases_per_month,
        "lead_time_median_seconds": seconds(report.lead_time_median),
        "lead_time_p90_seconds": seconds(report.lead_time_p90),
        "change_failure_rate": (
            None if report.change_failure_rate is None else float(report.change_failure_rate)
        ),
        "time_to_restore_median_seconds": seconds(report.time_to_restore_median),
        "unreleased_changes": report.unreleased_changes,
        "releases": [
            {
                "tag": s.tag,
                "published_at": s.published_at.isoformat(),
                "changes": s.changes,
                "failed": s.failed,
                "open_failures": s.open_failures,
            }
            for s in report.releases
        ],
    }


# -------------------------------------------------------------------------------- GitHub reads


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def next_link(header: str | None) -> str | None:
    """The ``rel="next"`` URL of a GitHub ``Link`` header."""
    for part in (header or "").split(","):
        target, _, rel = part.partition(";")
        if rel.strip() == 'rel="next"':
            return target.strip().strip("<>")
    return None


def _pages(get: Getter, url: str) -> Iterator[Any]:
    while url:
        items, following = get(url)
        yield from items
        url = following or ""


def read_releases(get: Getter, api: str) -> list[Release]:
    releases = []
    for item in _pages(get, f"{api}/releases?per_page=100"):
        if item["draft"] or item["prerelease"] or not item["published_at"]:
            continue
        commit, _ = get(f"{api}/commits/{quote(item['tag_name'], safe='')}")
        releases.append(
            Release(
                tag=item["tag_name"],
                commit_at=_time(commit["commit"]["committer"]["date"]),
                published_at=_time(item["published_at"]),
            )
        )
    return releases


def read_pulls(get: Getter, api: str) -> list[PullRequest]:
    pulls = []
    for item in _pages(get, f"{api}/pulls?state=closed&base=main&per_page=100"):
        if not item["merged_at"]:
            continue
        number = item["number"]
        commits = list(_pages(get, f"{api}/pulls/{number}/commits?per_page=100"))
        first = min(_time(c["commit"]["author"]["date"]) for c in commits)
        pulls.append(
            PullRequest(number=number, first_commit_at=first, merged_at=_time(item["merged_at"]))
        )
    return pulls


def read_bugs(get: Getter, api: str) -> list[Bug]:
    bugs = []
    for item in _pages(get, f"{api}/issues?state=all&labels=bug&per_page=100"):
        if "pull_request" in item:
            continue  # the issues endpoint also lists pull requests
        closed = item["closed_at"]
        bugs.append(
            Bug(
                number=item["number"],
                opened_at=_time(item["created_at"]),
                closed_at=None if closed is None else _time(closed),
            )
        )
    return bugs


def _is_revert(message: str) -> bool:
    first = message.splitlines()[0] if message else ""
    return first.startswith('Revert "') or first.startswith(("revert:", "revert("))


def read_reverts(get: Getter, api: str) -> list[Revert]:
    return [
        Revert(sha=item["sha"][:7], at=_time(item["commit"]["committer"]["date"]))
        for item in _pages(get, f"{api}/commits?sha=main&per_page=100")
        if _is_revert(item["commit"]["message"])
    ]


def _http_get(url: str) -> tuple[Any, str | None]:  # pragma: no cover - network
    if not url.startswith(f"{API_ROOT}/"):
        raise ValueError(f"refusing a URL outside the GitHub API: {url}")
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "uirasu-dora-metrics",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)  # noqa: S310 - https GitHub API only
    with urllib.request.urlopen(request, timeout=30) as answer:  # noqa: S310
        return json.load(answer), next_link(answer.headers.get("Link"))


def collect(
    repository: str,
) -> tuple[list[Release], list[PullRequest], list[Bug], list[Revert]]:  # pragma: no cover
    api = f"{API_ROOT}/repos/{repository}"
    return (
        read_releases(_http_get, api),
        read_pulls(_http_get, api),
        read_bugs(_http_get, api),
        read_reverts(_http_get, api),
    )


def main(now: datetime | None = None) -> int:
    repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not repository:
        raise SystemExit("set GITHUB_REPOSITORY to owner/name (GitHub Actions sets it).")
    releases, pulls, bugs, reverts = collect(repository)
    report = compute(releases, pulls, bugs, reverts, now=now or datetime.now(UTC))
    markdown = render_markdown(report)
    REPORT_MD.write_text(markdown, encoding="utf-8")
    REPORT_JSON.write_text(json.dumps(report_json(report), indent=2) + "\n", encoding="utf-8")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with Path(summary).open("a", encoding="utf-8") as handle:
            handle.write(markdown + "\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
