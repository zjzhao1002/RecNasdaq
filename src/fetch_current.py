from bs4 import BeautifulSoup
from datetime import datetime
import pandas as pd
import requests

URL = "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies"
HEADERS = {"User-Agent": "RecNASDAQ/1.0 (zjzhao1002@gmail.com)"}

def fetch_nasdaq_companies() -> pd.DataFrame:
    """Fetch the Nasdaq-100 companies table as a DataFrame."""
    response = requests.get(URL, headers=HEADERS, timeout=30)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'html.parser')
    table = soup.find("table", {'class': 'wikitable'})
    if table is None:
        raise ValueError("Nasdaq-100 companies table was not found on the page.")

    for reference in table.select("sup.reference"):
        reference.decompose()

    rows = table.find_all("tr")
    columns = [cell.get_text(" ", strip=True) for cell in rows[0].find_all("th")]
    data = [
        [cell.get_text(" ", strip=True) for cell in row.find_all(["th", "td"])]
        for row in rows[1:]
        if row.find("td") is not None
    ]
    return pd.DataFrame(data, columns=columns)

if __name__ == "__main__":
    date = datetime.today().date()
    df = fetch_nasdaq_companies()
    df.to_csv(f"current_{str(date)}.csv", index=False)
