import re
import pandas as pd
from datetime import datetime
from pathlib import Path
from .fetch_current import fetch_nasdaq_companies
from .fetch_historical import fetch_nasdaq_historical_components

COLUMNS = [
    "security", 
    "ticker", 
    "period_start_date", 
    "period_end_date", 
    "start_event_type",
    "end_event_type",
    "start_reason",
    "end_reason"
]

START_EVENT_TYPE = (
    "year_start", 
    "index_addition",
    "ticker_change",
    "name_change"
)

END_EVENT_TYPE = (
    "year_end",
    "index_removal",
    "ticker_change",
    "name_change"
)

def normalize_ticker(value: str) -> str:
    """Normalize whitespace and case without guessing historical ticker aliases."""
    return value.strip().upper()

def present(value):
    return pd.notna(value) and str(value).strip().lower() not in {"", "none"}

def select_by_year(df: pd.DataFrame, year: int) -> pd.DataFrame:
    """Return historical changes in the requested calendar year."""
    if "Date" in df.columns:
        dates = pd.to_datetime(df["Date"], format="%Y.%m.%d")
    if "Effective Date" in df.columns:
        dates = pd.to_datetime(df["Effective Date"], format="%Y.%m.%d")
    return df.loc[dates.dt.year == year].copy()

def _historical_symbols(changes: pd.DataFrame, renames: pd.DataFrame) -> pd.DataFrame:
    """Resolve modern symbols in source rows without conflating reused tickers."""
    changes = changes.copy()
    if renames.empty:
        return changes
    def key(value):
        return re.sub(r"[^a-z0-9]", "", str(value).lower())

    ordered = renames.sort_values("Effective Date", ascending=False)
    for index, row in changes.iterrows():
        for action in ("Added", "Removed"):
            if not present(row[f"{action} Ticker"]):
                continue
            ticker = normalize_ticker(str(row[f"{action} Ticker"]))
            name = row[f"{action} Security"]
            for _, rename in ordered.iterrows():
                aliases = [key(rename["Old Security"]), key(rename["New Security"])]
                matches = any(alias and key(name) and
                              (key(name).startswith(alias) or alias.startswith(key(name)))
                              for alias in aliases)
                if (row["Date"] < rename["Effective Date"] and matches
                        and ticker == normalize_ticker(str(rename["New Ticker"]))):
                    ticker = normalize_ticker(str(rename["Old Ticker"]))
                    name = rename["Old Security"]
            changes.at[index, f"{action} Ticker"] = ticker
            changes.at[index, f"{action} Security"] = name
    return changes


def _periods(records: dict, changes: pd.DataFrame, renames: pd.DataFrame):
    """Undo dated events from the closing roster, retaining each active period."""
    dates = list(changes.get("Date", [])) + list(renames.get("Effective Date", []))
    sample = next(iter(records.values()), {})
    year = int(str(sample.get("period_start_date") or
                   (min(dates) if dates else datetime.today().strftime("%Y.%m.%d")))[:4])
    start = sample.get("period_start_date") or f"{year}.01.01"
    end = sample.get("period_end_date") or f"{year + 1}.01.01"
    boundary_type = sample.get("end_event_type", "year_end")

    def period(ticker, name, end_date, end_type, reason=""):
        return dict(zip(COLUMNS, [name, ticker, start, end_date,
                                 "year_start", end_type, "", reason]))

    active = {ticker: period(ticker, row["security"], end, boundary_type)
              for ticker, row in records.items()}
    finished = []

    def finish(record, date, event_type, reason):
        record = record.copy()
        record.update(period_start_date=date, start_event_type=event_type,
                      start_reason=reason if present(reason) else "")
        # Same-day transitions can create an empty identity period.
        if record["period_start_date"] < record["period_end_date"]:
            finished.append(record)

    for date in sorted(set(dates), reverse=True):
        if not start <= date < end:
            continue
        day_changes = changes.loc[changes["Date"] == date]
        pending_additions = []
        # Undo all additions first, then restore all removals on this date.
        for _, row in day_changes.iterrows():
            if present(row["Added Ticker"]):
                ticker = normalize_ticker(str(row["Added Ticker"]))
                if ticker in active:
                    finish(active.pop(ticker), date, "index_addition", row["Reason"])
                else:
                    pending_additions.append((ticker, row["Reason"]))
        for _, row in day_changes.iterrows():
            if present(row["Removed Ticker"]):
                ticker = normalize_ticker(str(row["Removed Ticker"]))
                if ticker in active:
                    raise ValueError(f"{date}: removal of already active ticker {ticker}")
                active[ticker] = period(ticker, row["Removed Security"], date,
                                        "index_removal", row["Reason"])

        if renames.empty:
            continue
        for _, row in renames.loc[renames["Effective Date"] == date].iterrows():
            old = normalize_ticker(str(row["Old Ticker"]))
            new = normalize_ticker(str(row["New Ticker"]))
            if new not in active:
                continue  # This security was outside the index at the transition.
            later = active.pop(new)
            event_type = "name_change" if old == new else "ticker_change"
            addition_reason = next((reason for ticker, reason in pending_additions
                                    if ticker == old), None)
            if addition_reason is not None:
                later["security"] = row["New Security"]
                finish(later, date, "index_addition", addition_reason)
                continue
            if later["period_end_date"] == date:
                # A same-day index exit has no period under the new identity.
                earlier = later.copy()
                earlier.update(ticker=old, security=row["Old Security"])
            else:
                later["security"] = row["New Security"]
                finish(later, date, event_type, row["Reason"])
                earlier = period(old, row["Old Security"], date, event_type, row["Reason"])
            if old in active:
                raise ValueError(f"{date}: rename collides with active ticker {old}")
            active[old] = earlier

        # A source may report a same-day addition under the pre-rename symbol.
        for ticker, reason in pending_additions:
            if ticker in active:
                finish(active.pop(ticker), date, "index_addition", reason)

    for record in active.values():
        if record["period_start_date"] < record["period_end_date"]:
            finished.append(record)
    result = pd.DataFrame(finished, columns=COLUMNS)
    return result.sort_values(["ticker", "period_start_date"]).reset_index(drop=True)


def apply_historical_changes(members: dict, records: dict, df_changes: pd.DataFrame) -> pd.DataFrame:
    """Build membership periods; keep source events for the subsequent rename pass.

    records is the closing-roster seed, left intact so apply_renames can replay
    both event types together. members is updated to the inferred opening roster.
    """
    empty_renames = pd.DataFrame(columns=["Effective Date"])
    result = _periods(records, df_changes, empty_renames)
    members.clear()
    members.update({row["Ticker"]: row["Company"]
                    for _, row in get_current_members(result).iterrows()})
    result.attrs["historical_changes"] = df_changes.copy()
    return result


def apply_renames(records: dict, df_history: pd.DataFrame, df_renames: pd.DataFrame) -> pd.DataFrame:
    """Replay membership and identity events in date order, returning period rows."""
    if df_renames.empty:
        return df_history.copy()
    changes = df_history.attrs.get("historical_changes")
    if changes is None:
        raise ValueError("df_history must come from apply_historical_changes")
    changes = _historical_symbols(changes, df_renames)
    return _periods(records, changes, df_renames)

def reconstruct_by_year(df_list: pd.DataFrame, df_changes: pd.DataFrame,
                        df_renames: pd.DataFrame, year: int | None = None,
                        as_of=None) -> pd.DataFrame:
    """Build half-open periods; as_of limits the current year's observed history."""
    if year is None:
        dates = list(df_changes.get("Date", [])) + list(df_renames.get("Effective Date", []))
        year = int(min(dates)[:4]) if dates else datetime.today().year
    end_date = f"{year + 1}.01.01"
    end_type = "year_end"
    if as_of is not None and pd.Timestamp(as_of).year == year:
        end_date = (pd.Timestamp(as_of) + pd.Timedelta(days=1)).strftime("%Y.%m.%d")
        end_type = ""  # Snapshot cutoff, not an actual removal or year end.


    members = {
        normalize_ticker(str(row["Ticker"])): row["Company"]
        for _, row in df_list.iterrows() if present(row["Ticker"])
    }

    records = {
        ticker: {"security": name, "ticker": ticker,
                 "period_start_date": f"{year}.01.01", "period_end_date": end_date, 
                 "start_event_type": "year_start", "end_event_type": end_type,
                 "start_reason": "", "end_reason": ""}
        for ticker, name in members.items()
    }

    df_history = apply_historical_changes(members, records, df_changes)
    df_result = apply_renames(records, df_history, df_renames)
    return df_result

def get_current_members(df: pd.DataFrame) -> pd.DataFrame:
    """Return identities present immediately before the year's first events."""
    opening = df.loc[df["start_event_type"] == "year_start", ["security", "ticker"]]
    if opening["ticker"].duplicated().any():
        raise ValueError("Multiple opening periods for the same ticker")
    return (opening.rename(columns={"security": "Company", "ticker": "Ticker"})
            .sort_values("Ticker").reset_index(drop=True))

def reconstruct(rename_evnets: Path, output_path: Path, year_to_end: int=2007):
    if year_to_end < 2007:
        print("Wikipedia only provides historical components from 2007.")
        return

    output_path = Path(output_path)
    output_path.mkdir(parents=True, exist_ok=True)
    df_current = fetch_nasdaq_companies()
    df_historical = fetch_nasdaq_historical_components()
    df_renames = pd.read_csv(rename_evnets, keep_default_na=False)
    # Reconcile source symbols using the complete rename history, including
    # renames later than the year currently being reconstructed.
    df_historical = _historical_symbols(df_historical, df_renames)
    fetch_date = datetime.today().date()
    year = fetch_date.year

    while year >= year_to_end:
        if year == fetch_date.year:
            df_year_current = df_current.copy()[["Company", "Ticker"]]
        print(f"Reconstructing {year}")
        selected_changes = select_by_year(df_historical, year)
        selected_renames = select_by_year(df_renames, year)

        # Output the all changes of certain year
        df_year_history = reconstruct_by_year(
            df_year_current, selected_changes, selected_renames, year, fetch_date
        )
        df_year_history.to_csv(f"{output_path}/history_{year}.csv", index=False)

        # Output the members at the beginning ot the year.
        df_year_current = get_current_members(df_year_history)
        df_year_current.to_csv(f"{output_path}/members_{year}.csv", index=False)
        year -= 1
