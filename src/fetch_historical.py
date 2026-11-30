from bs4 import BeautifulSoup
from datetime import datetime
import pandas as pd
import requests

URL = "https://en.wikipedia.org/wiki/Historical_components_of_the_Nasdaq-100"
HEADERS = {"User-Agent": "RecNASDAQ/1.0 (zjzhao1002@gmail.com)"}

def fetch_nasdaq_historical_components() -> pd.DataFrame:
    """Fetch component changes with flattened Added and Removed columns."""
    response = requests.get(URL, headers=HEADERS, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'html.parser')
    table = soup.find("table", {'class': 'wikitable'})
    if table is None:
        raise ValueError("Nasdaq-100 historical components table was not found on the page.")

    for reference in table.select("sup.reference"):
        reference.decompose()

    columns = [
        "Date", "Added Ticker", "Added Security",
        "Removed Ticker", "Removed Security", "Reason",
    ]
    data = []
    spans = {}
    for row in table.find_all("tr"):
        if row.find("td") is None:
            continue
        values = {}
        for index, (text, remaining) in list(spans.items()):
            values[index] = text
            if remaining == 1:
                del spans[index]
            else:
                spans[index] = (text, remaining - 1)

        index = 0
        for cell in row.find_all(["th", "td"], recursive=False):
            while index in values:
                index += 1
            text = cell.get_text(" ", strip=True)
            rowspan = int(cell.get("rowspan", 1)) # type: ignore
            for _ in range(int(cell.get("colspan", 1))): # type: ignore
                values[index] = text
                if rowspan > 1:
                    spans[index] = (text, rowspan - 1)
                index += 1
        data.append([values.get(index, "") for index in range(len(columns))])

    df_raw = pd.DataFrame(data, columns=columns)
    df_cleaned = format_dates(df_raw)
    df_cleaned = df_cleaned.replace(r"^\s*$", "None", regex=True).fillna("None")

    return df_cleaned

def format_dates(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy with Date formatted as YYYY.MM.DD."""
    cleaned = df.copy()
    cleaned["Date"] = pd.to_datetime(
        cleaned["Date"], format="%B %d, %Y"
    ).dt.strftime("%Y.%m.%d")
    return cleaned

if __name__ == "__main__":
    date = datetime.today().date()
    df_cleaned = fetch_nasdaq_historical_components()
    df_cleaned.to_csv(f"historical_{str(date)}.csv", index=False)
