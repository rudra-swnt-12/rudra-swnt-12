# Profile dashboard

The README keeps the original introduction. The technology stack and social links use native Markdown and local SVG icons.
The statistics and contribution calendar use separate transparent SVGs with
Fira Code glyph outlines and dark and light variants.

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

- Contributions, active days and streaks use a rolling 365-day UTC window. The
  heatmap shows the current calendar month and the five preceding months. A current streak may end yesterday if today is still inactive.
- Commits are GitHub's commit contributions for that same period.
- Opened/merged pull requests and issues are visible-user totals.
- Contributed repositories are GitHub's recent external contribution count.
- Stars are summed across publicly owned, non-fork repositories.
- Language distribution is based on bytes in publicly owned, non-fork repositories
  with the profile repository excluded, not programming proficiency.
- Private numbers may be missing; the regular workflow uses only the repository's
  scoped token. Scheduled executions can be delayed or disabled by GitHub.

## Customize

The five section headings use 24 px Fira Code at weight 600, with bold native
category labels and regular supporting text. Native heading rules and a single
line break separate the sections. Run `python scripts/generate_headings.py`
after changing a heading or its theme.

Edit the technology rows and social links in `README.md`. Static icons are in
`assets/icons/`. Update the badge list in `scripts/generate_badges.py` and run
that script to regenerate the themed SVG badges. The renderer updates only the four themed metric SVGs. The
original typing greeting uses its existing image URL.

## Attributions

Fira Code is licensed under the SIL Open Font License (see `assets/fonts/OFL.txt`).
Most brand paths are from [Simple Icons](https://simpleicons.org/) (see
`config/simple-icons-license.txt`). The Matplotlib icon is from
[Devicon](https://devicon.dev/) under the MIT license (see `config/devicon-license.txt`).
The pgvector badge uses the PostgreSQL mark. NVIDIA's icon
identifies Triton Inference Server. Brand marks remain subject to their respective
trademark terms.

## Preview and deployment notes

A push to the preview branch runs this workflow and may create a follow-up commit
on that branch. Scheduled and manual runs require the workflow to exist on the
default branch; schedules run only on that branch and can be delayed or disabled
for inactivity. Contents write is needed to commit updated SVGs; branch protection
or repository Actions settings may prevent the push. No personal token is stored
in the repository. If the default token cannot read the public GraphQL data,
inspect the failed workflow before configuring an additional credential.
