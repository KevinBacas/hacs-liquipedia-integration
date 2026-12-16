# HACS Liquipedia Integration

A Home Assistant custom integration that tracks an esports team or a tournament
on Liquipedia.

## Features

- Find a team's matches automatically across League of Legends, Counter-Strike, Rocket League, and Valorant
- Follow an ongoing tournament or one starting in the next 30 days, with an optional team filter
- Keep manual Match Schedule page entry available for unlisted tournaments
- Track the next scheduled match separately for each roster, even within the same game
- Create a match-running binary sensor when Liquipedia explicitly marks a match live
- Expose the match title, both team names, tournament, and format as attributes

## Installation

### Via HACS (Recommended)

1. Ensure you have [HACS](https://hacs.xyz/) installed
2. Go to HACS → Integrations
3. Click the three dots in the top right corner and select "Custom repositories"
4. Add this repository URL and select "Integration" as the category
5. Click "Add"
6. Search for "Liquipedia Integration" and install it
7. Restart Home Assistant

### Manual Installation

1. Copy the `custom_components/liquipedia` folder to your Home Assistant's `custom_components` directory
2. Restart Home Assistant
3. Go to Configuration → Integrations
4. Click the "+" button and search for "Liquipedia"

## Configuration

Go to **Settings → Devices & services → Add integration**, search for
**Liquipedia Integration**, and choose a tracking mode.

- **Follow a team.** Enter the team name and select one or more supported games.
  For each game, select one or more Liquipedia pages. If a team is missing,
  enter its page title manually, one title per line. Manual titles are added
  to your selection. Open **Configure** on the entry to change games or pages.
  Deselecting a page removes its two roster entities.
- **Follow a tournament.** Choose a game and select an ongoing or upcoming
  tournament, or enter its schedule page manually. The team filter is optional.
  Enter the team's Liquipedia page title as it appears in the results (for
  example, `Team Liquid`). You can change or clear the filter in the entry's
  configuration. Existing tournament entries keep their entities on upgrade.

## Usage

### Team tracking

One device represents the organization. Each selected team page gets an
**Upcoming Match** timestamp and a **Match Running** binary sensor. The latter
turns on only when Liquipedia explicitly marks a match as live. You can show
different opponents or simultaneous live matches on the same dashboard.

For example, to follow three Gentle Mates rosters, select **Valorant** and
**Rocket League**. Under Valorant, select both the main and Game Changers
pages if Liquipedia lists them separately. Under Rocket League, select the
main page. This creates six roster entities. A separate roster requires its
own team page with a match feed. Two aliases of the same page count once.

**Upgrading from v1.3** keeps your existing selections and both organization-wide
entities with their current IDs. The new roster entities appear automatically.
For new organizations the two global entities are disabled by default.
You can enable them on the device's entity list to see the earliest upcoming
match and whether any selected roster is live.

Roster attributes include `game`, `team_page` and `source_url`. When a match is
present, details include the opponent, tournament, teams and format. The global
entities also report `tracked_pages`, `unavailable_pages`, `unavailable_games`
and `data_complete`. A failed page makes its own pair unavailable. Other
rosters keep working, including those in the same game. With partial data,
the global live sensor is on if a live match is confirmed and unknown otherwise.

Liquipedia caches team pages, so updates may lag behind the main ticker.
Uncached page requests are spaced at least 30 seconds apart. A first refresh
of three pages can take over a minute.

### Tournament tracking

Each tournament keeps a single upcoming timestamp and live binary sensor.
The list comes from the selected wiki’s tournament ticker, using a rolling
30-day window. Finished tournaments are excluded. Selecting a tournament uses
its embedded match table or an existing Match Schedule link; tournaments without
a supported schedule require manual entry. Availability depends on Liquipedia’s
data and ticker support for the game.

For manual entry, enter the title of the tournament's Match Schedule page, exactly as it appears
after the game name in its Liquipedia URL. For example, this URL:
`https://liquipedia.net/leagueoflegends/First_Stand_Tournament/2026/Match_Schedule`
uses the page title `First Stand Tournament/2026/Match Schedule`. Choose a page
with a Match Schedule table. The sensor will show a time when the schedule lists
an upcoming match.

The integration refreshes data every five minutes using Liquipedia's MediaWiki
API. With no future match in the source, the timestamp sensor has no value.

## Supported Games for Tournament Tracking

- League of Legends
- Counter-Strike
- Dota 2
- Valorant
- Overwatch
- Hearthstone
- StarCraft
- StarCraft II

## Contributing

Contributions are welcome. See the [maintainer guide](docs/maintainers.md) for
the code map and local validation commands.

### CI and releases

Every pull request targeting `main` runs Ruff, pytest, hassfest, and HACS validation.
Apply exactly one version label before merging it:

| Label | Use when the change is… |
|-------|--------------------------|
| `bump:patch` | a backwards-compatible bug fix |
| `bump:minor` | backwards-compatible new functionality |
| `bump:major` | a breaking change |

When validation succeeds for a labeled pull request from this repository, CI
can publish a GitHub release candidate tagged as
`v{new-version}-rc.{workflow-run-number}`. Each new workflow run
gets a version that Home Assistant can recognize as a separate update.
Once the pull request is merged, the stable release workflow validates the merge
commit, tags it with the updated manifest, and publishes the GitHub release.

This follows [Semantic Versioning](https://semver.org/). Use Conventional
Commits (`fix:`, `feat:`, and `feat!:` or a `BREAKING CHANGE:` footer) in the
pull request commits to make the correct label easy for reviewers to choose.
The label remains the explicit release decision used by automation.

The repository settings must allow `github-actions[bot]` to push its release
commit to `main`; if branch protection is enabled, permit this app to bypass
the rule.

## License

This project is licensed under the MIT License - see the LICENSE file for details.

## Disclaimer

Match data comes from [Liquipedia](https://liquipedia.net/) and is available
under [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). The
integration is independent of Liquipedia and Team Liquid.
