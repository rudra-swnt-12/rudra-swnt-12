# Profile dashboard

The README keeps the original introduction. Its three custom visual components are
generated as portable SVGs with embedded Fira Code glyph outlines. There are dark
and light variants, plus six native GitHub expandable skill sections.

## Update

The workflow runs every six hours (on UTC minutes 17), can be run manually, and
refreshes the cards when the generator or configuration changes. GitHub's own
GraphQL API supplies data, not a third-party card server. The workflow token
needs repository contents write permission. No separate personal token is needed
for the public-view metrics. If fetching or rendering fails, the last committed
SVGs are kept.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python scripts/generate_profile.py --demo --out /tmp/profile-demo
# Live (must be an authenticated, permitted GitHub API token):
GITHUB_TOKEN=... python scripts/generate_profile.py --login rudra-swnt-12
```

Do not commit the demo output to main. Demo renders carry a visible sample-data
label. The initial live cards may say 'awaiting first sync'; workflow-generated
cards are the authoritative values.

## Metrics

- Contributions, active days and streaks refer to the displayed rolling 365-day
  UTC calendar. A current streak may end yesterday if today is still inactive.
- Commits are GitHub's commit contributions for that same period.
- Opened/merged pull requests and issues are visible-user totals.
- Contributed repositories are GitHub's recent external contribution count.
- Stars are summed across publicly owned, non-fork repositories.
- Language distribution is based on bytes in publicly owned, non-fork repositories
  with the profile repository excluded, not programming proficiency.
- Private numbers may be missing; the regular workflow uses only the repository's
  scoped token. Scheduled executions can be delayed or disabled by GitHub.

## Customize

Edit `config/stack.json` to adjust technologies. Cards use the shared theme and
geometry in `scripts/generate_profile.py`. The original banner and typing greeting
still use their pre-existing third-party URLs. Our dashboard cards don't.

## Attributions

Fira Code is licensed under the SIL Open Font License (see
`assets/fonts/OFL.txt`). Technology icon paths are from [Simple Icons](https://simpleicons.org/)
(see `config/simple-icons-license.txt`); product marks remain subject to their
respective trademark terms. Generic letter labels are used when exact brand
artwork was not available.

## Preview and deployment notes

The stack is a curated subset of the technologies listed in the original README;
please review it for current accuracy. The Matplotlib icon is from Devicon under the MIT license (see `config/devicon-license.txt`).
The checked-in cards initially show placeholders rather than sample metrics.
The live API query and the Actions token's access must be verified with a successful
run. API results reflect the token's visibility and GitHub's contribution rules;
the repository count is not a complete all-time count. The cards use UTC and
streaks are bounded by the 365-day window.

A push to the preview branch runs this workflow and may create a follow-up commit
on that branch. Scheduled and manual runs require the workflow to exist on the
default branch; schedules run only on that branch and can be delayed or disabled
for inactivity. Contents write is needed to commit updated SVGs; branch protection
or repository Actions settings may prevent the push. No personal token is stored
in the repository. If the default token cannot read the public GraphQL data,
inspect the failed workflow before configuring an additional credential.
