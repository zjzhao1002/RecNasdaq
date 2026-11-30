from src.reconstruct import reconstruct
import argparse
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parent
RENAME_EVENT_DEFAULT = ROOT / "nasdaq100_rename.csv"

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Usage: "
    )
    parser.add_argument("--output", type=str, metavar="PATH", help="The output path to save data.")
    parser.add_argument("--events", type=str, metavar="PATH", help="The csv file contains rename events")
    parser.add_argument("--year", type=int, help="The year to end reconstruction.")
    return parser

def main():

    args = build_parser().parse_args()
    output_path = args.output
    rename_events = args.events
    year_to_end = args.year

    rename_events = Path(rename_events) if rename_events is not None else RENAME_EVENT_DEFAULT
    if not rename_events.is_file():
        raise FileNotFoundError(f"Rename events file not found: {rename_events}")

    if output_path is None:
        output_path = ROOT / "data" / str(datetime.today().date())
        output_path.mkdir(parents=True, exist_ok=True)

    if year_to_end is None:
        year_to_end = 2007

    reconstruct(rename_events, output_path, year_to_end)

if __name__ == "__main__":
    main()
