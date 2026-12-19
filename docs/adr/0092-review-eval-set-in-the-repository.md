# 0092. Review Eval Set in the Repository

- **Date:** 2026-12-18
- **Status:** Accepted
- **Relates to:** ADR 0012

## Context

Automated code review runs on this repository, and nobody knew how many real bugs it misses or how
often it complains about sound code. `claude code-review eval` answers that: it reviews pull requests
that already have a known outcome and scores the comments. It needs a set of cases, and the owner
decided where that set lives and how the first run is paid for.

## Decision

1. **Place:** the set lives in `.claude/code-review/eval/`, the folder the tool reads by default, and
   enters by pull request. Run results stay out of Git.
2. **First cases:** three merged pull requests that later needed a fix (#120, #194 and #82), each with
   the file, line and failure the reviewer should have reported, and one with no known bug (#88), to
   measure noise.
3. **First run:** one review per case on the model used for daily reviews. Runs are started by hand,
   never by CI, because each one spends the owner's plan allowance.

**User rationale:** Keeping the set in the repository lets the same cases run again on any computer and
be compared over time, in the folder the tool already reads. The bugs are already public, so the set
exposes nothing new. The first run uses the model of the daily reviews, so it measures the review that
really happens, and one review per case gives a first number without spending much of the plan.

## Considered Options

- **Only on the owner's machine, outside Git:** nothing public and nothing to undo, but the set is lost
  with the folder and no other machine can repeat the run.
- **No set for now:** no work, and no measure of what the review misses.
- **Sonnet for the first run:** cheaper, but the tool warns that a small model can accept a near miss,
  so recall reads high.
- **Three reviews per case:** steadier numbers at three times the use.

## Consequences

- Baseline, 2026-12-18, `claude-opus-5-5` at level high: 2 of 3 known bugs caught (#82 missed) and two
  important comments on #88. With three bugs, the tool puts real recall anywhere from 21% to 94%.
- Four cases are too few to change review rules: one lucky or unlucky review moves the result. The
  set grows with real fixed bugs before any `REVIEW.md` rule is proposed.
- The cases hold commit ids and descriptions of fixed bugs that are already public, and no private data.
- Removing the set takes another pull request; its history stays public.
