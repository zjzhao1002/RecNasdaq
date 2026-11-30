# RecNasdaq

Reconstruct Nasdaq-100 membership year by year, working backward from the current
roster. The project combines Wikipedia membership changes with a local CSV of
company-name and ticker changes collected manually.

Every run fetches the current roster and historical changes from Wikipedia and
rereads the rename CSV. Saved snapshots are used by the tests, not as cached
inputs to the command-line reconstruction.

## Setup

Requires Python 3.13 or newer, [uv](https://docs.astral.sh/uv/), and an internet
connection for fetching Wikipedia data.

From the project root:

```sh
uv sync
```

Dependencies include pandas, requests, and Beautiful Soup.

## Usage

Run the reconstruction with defaults:

```sh
uv run main.py
```

This reconstructs the current year through 2007, inclusive, and writes results to
`data/YYYY-MM-DD/` beneath the project root. The directory date is the local run
date.

Specify the earliest year, output directory, or rename CSV:

```sh
uv run main.py --year 2015 --output data/custom --events nasdaq100_rename.csv
```

| Argument | Meaning | Default |
| --- | --- | --- |
| `--year` | Earliest year to reconstruct, inclusive | `2007` |
| `--output PATH` | Directory for generated CSV files; created if missing | `<project>/data/<run-date>` |
| `--events PATH` | CSV containing dated ticker and name changes | `<project>/nasdaq100_rename.csv` |

Use `uv run main.py --help` to display the available arguments. Reconstruction
before 2007 is not supported. Running again with the same output directory
overwrites files for the reconstructed years.

## Output

Two files are generated for each year:

```text
data/<run-date>/
    history_2026.csv
    members_2026.csv
    history_2025.csv
    members_2025.csv
    ...
    history_2007.csv
    members_2007.csv
```

### Annual history: `history_YEAR.csv`

Each row describes one continuous membership period under a particular ticker
and security name. A security can have multiple rows in a year because of a
rename, ticker change, or index exit and reentry.

| Column | Meaning |
| --- | --- |
| `security` | Security name for the period |
| `ticker` | Ticker for the period |
| `period_start_date` | Inclusive start of the period |
| `period_end_date` | Exclusive end of the period |
| `start_event_type` | Event or calendar boundary starting the period |
| `end_event_type` | Event or calendar boundary ending the period |
| `start_reason` | Explanation associated with the start event, if available |
| `end_reason` | Explanation associated with the end event, if available |

Dates use `YYYY.MM.DD`. A period `[2020.03.01, 2020.09.01)` includes March 1 and
ends before September 1.

Start event types are `year_start`, `index_addition`, `ticker_change`, and
`name_change`. End event types are `year_end`, `index_removal`, `ticker_change`,
and `name_change`.

Completed years use January 1 of the following year as their exclusive closing
boundary. For the current year, ongoing periods end at the day after the fetch
date and have a blank `end_event_type`. This marks the observed snapshot cutoff;
it does not indicate an actual index removal. Calendar boundaries normally have
blank reasons.

For example, an illustrative ticker change on June 1 produces two periods:

| security | ticker | period_start_date | period_end_date | start_event_type | end_event_type |
| --- | --- | --- | --- | --- | --- |
| Old Name | OLD | 2020.01.01 | 2020.06.01 | year_start | ticker_change |
| New Name | NEW | 2020.06.01 | 2021.01.01 | ticker_change | year_end |

The ticker transition does not itself represent an index exit and reentry.
Name-only changes also split periods, while retaining the same ticker.

### Opening roster: `members_YEAR.csv`

Contains `Company` and `Ticker` for the reconstructed opening roster. It is
selected from annual periods whose `start_event_type` is `year_start`, then used
as the closing roster when reconstructing the preceding year.

## Rename events

The default input is [nasdaq100_rename.csv](nasdaq100_rename.csv). Custom files
should retain its column names:

| Column | Meaning |
| --- | --- |
| `Old Security` | Name before the transition |
| `Old Ticker` | Ticker before the transition |
| `New Security` | Name after the transition |
| `New Ticker` | Ticker after the transition |
| `Effective Date` | Transition date in `YYYY.MM.DD` format |
| `Reason` | Explanation of the transition |
| `Source` | Supporting reference; retained in the input, not exported in history files |

Use equal old and new tickers for a name-only change. Rename events are applied
when the relevant security is an index member at the transition. Changes outside
its membership periods do not introduce new index members.

Update this CSV as additional identity changes are identified, then rerun
`main.py` to regenerate the history.

## How reconstruction works

1. Fetch the current roster and historical additions and removals.
2. Read the rename CSV and reconcile modern symbols used in older source rows.
3. Starting with the current year, undo membership and identity events in reverse
   date order to build membership periods.
4. Write the annual history and opening roster, then continue to the prior year.

The implementation is in [src/reconstruct.py](src/reconstruct.py).
`_historical_symbols` reconciles symbols using effective dates and company-name
matching. `_periods` performs the shared backward event replay.
`apply_historical_changes` builds initial periods, and `apply_renames` replays
membership events together with renames to preserve their chronological order.
`get_current_members` extracts the opening roster.

## Data sources and limitations

The fetchers read the Wikipedia pages configured in
[src/fetch_current.py](src/fetch_current.py) and
[src/fetch_historical.py](src/fetch_historical.py):

- [Current Nasdaq-100 companies](https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies)
- [Historical Nasdaq-100 components](https://en.wikipedia.org/wiki/Historical_components_of_the_Nasdaq-100)

Results depend on the completeness and consistency of those tables and the local
rename CSV. Missing identity changes cannot be recovered automatically. Symbol
reconciliation uses normalized company-name prefixes, which are heuristic and
may need review for ambiguous names or reused tickers.

There is no permanent security identifier. Corporate splits and acquisitions in
the rename CSV are processed as the supplied identity transitions; the program
does not independently establish legal security continuity. Multiple share
classes can produce more than 100 security rows, and annual history can contain
additional rows for changes during the year.

Fetching can fail if Wikipedia is unavailable or its table structure changes.
The two pages are fetched separately, so their contents are not an atomic
snapshot. The current year is partial, and updated inputs may change results on
later runs. The command does not archive the raw fetched tables alongside its
outputs.

## Tests

Run the offline regression suite:

```sh
uv run python -m unittest discover -s tests -v
```

Tests cover repeated membership, ticker and name transitions, same-day events,
reused symbols, snapshot boundaries, and reconstruction across 2007–2026 using
saved input CSVs. Network fetches are mocked in the integration test.
