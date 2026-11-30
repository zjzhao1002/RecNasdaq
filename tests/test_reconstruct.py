import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

from src import reconstruct as r

CHANGES = ['Date', 'Added Ticker', 'Added Security', 'Removed Ticker', 'Removed Security', 'Reason']
RENAMES = ['Old Security', 'Old Ticker', 'New Security', 'New Ticker', 'Effective Date', 'Reason']


def roster(*pairs):
    return pd.DataFrame(pairs, columns=['Ticker', 'Company'])


def changes(*rows):
    return pd.DataFrame(rows, columns=CHANGES)


def renames(*rows):
    return pd.DataFrame(rows, columns=RENAMES)


class ReconstructionTests(unittest.TestCase):
    def test_repeated_membership_and_input_order(self):
        events = changes(
            ['2020.03.01', 'A', 'Alpha', 'B', 'Beta', 'March'],
            ['2020.09.01', 'B', 'Beta', 'A', 'Alpha', 'September'],
        )
        result = r.reconstruct_by_year(roster(('B', 'Beta'), ('C', 'Constant')), events, renames(), 2020)
        self.assertEqual(result.ticker.tolist(), ['A', 'B', 'B', 'C'])
        beta = result.loc[result.ticker == 'B']
        self.assertEqual(beta.period_start_date.tolist(), ['2020.01.01', '2020.09.01'])
        self.assertEqual(beta.period_end_date.tolist(), ['2020.03.01', '2021.01.01'])
        self.assertEqual(beta.start_reason.tolist(), ['', 'September'])
        self.assertEqual(r.get_current_members(result).Ticker.tolist(), ['B', 'C'])

    def test_rename_between_addition_and_removal(self):
        events = changes(
            ['2020.02.01', 'OLD', 'Old Name', 'None', 'None', 'join'],
            ['2020.10.01', 'None', 'None', 'NEW', 'New Name', 'exit'],
        )
        identities = renames(['Old Name', 'OLD', 'New Name', 'NEW', '2020.06.01', 'rename'])
        result = r.reconstruct_by_year(roster(), events, identities, 2020).set_index('ticker')
        self.assertEqual(result.loc['OLD', 'period_end_date'], '2020.06.01')
        self.assertEqual(result.loc['NEW', 'period_start_date'], '2020.06.01')
        self.assertEqual(result.loc['NEW', 'end_event_type'], 'index_removal')
        self.assertTrue(r.get_current_members(result.reset_index()).empty)

    def test_name_only_and_chained_ticker_changes(self):
        identities = renames(
            ['Middle', 'B', 'Latest', 'C', '2020.09.01', 'second'],
            ['Original', 'A', 'Middle', 'B', '2020.03.01', 'first'],
            ['Latest', 'C', 'Renamed', 'C', '2020.11.01', 'name'],
        )
        result = r.reconstruct_by_year(roster(('C', 'Renamed')), changes(), identities, 2020)
        self.assertEqual(len(result), 4)
        self.assertEqual(result.loc[result.start_event_type == 'name_change', 'security'].tolist(), ['Renamed'])
        opening = r.get_current_members(result)
        self.assertEqual(opening.iloc[0].to_dict(), {'Company': 'Original', 'Ticker': 'A'})

    def test_same_day_exit_and_inactive_rename(self):
        events = changes(['2023.06.07', 'GEHC', 'GE HealthCare', 'FI', 'Fiserv', 'exit'])
        identities = renames(
            ['Fiserv', 'FISV', 'Fiserv', 'FI', '2023.06.07', 'listing'],
            ['Outside', 'OUT', 'Outside New', 'OUT2', '2023.07.01', 'irrelevant'],
        )
        result = r.reconstruct_by_year(roster(('GEHC', 'GE HealthCare')), events, identities, 2023)
        self.assertEqual(set(result.ticker), {'FISV', 'GEHC'})
        self.assertEqual(r.get_current_members(result).Ticker.tolist(), ['FISV'])
        self.assertEqual(result.set_index('ticker').loc['FISV', 'end_event_type'], 'index_removal')

    def test_snapshot_cutoff_and_no_events(self):
        result = r.reconstruct_by_year(roster(('A', 'Alpha')), changes(), renames(), 2026, '2026-11-30')
        self.assertEqual(result.iloc[0].period_start_date, '2026.01.01')
        self.assertEqual(result.iloc[0].period_end_date, '2026.12.01')
        self.assertEqual(result.iloc[0].end_event_type, '')
        self.assertEqual(r.get_current_members(result).Ticker.tolist(), ['A'])
        self.assertEqual(r.reconstruct_by_year(roster(), changes(), renames(), 2020).columns.tolist(), r.COLUMNS)

    def test_same_day_addition_under_old_symbol(self):
        events = changes(['2020.06.01', 'OLD', 'Original', 'None', 'None', 'join'])
        identities = renames(['Original', 'OLD', 'Renamed', 'NEW', '2020.06.01', 'rename'])
        result = r.reconstruct_by_year(roster(('NEW', 'Renamed')), events, identities, 2020)
        self.assertEqual(result.ticker.tolist(), ['NEW'])
        self.assertEqual(result.iloc[0].start_event_type, 'index_addition')
        self.assertEqual(result.iloc[0].start_reason, 'join')
        self.assertTrue(r.get_current_members(result).empty)

    def test_reused_ticker_disambiguation(self):
        identities = renames(['Hansen Natural', 'HANS', 'Monster Beverage', 'MNST', '2012.01.09', 'rename'])
        events = changes(
            ['2008.11.10', 'None', 'None', 'MNST', 'Monster Worldwide', 'exit'],
            ['2011.12.19', 'MNST', 'Hansen Natural', 'None', 'None', 'join'],
        )
        normalized = r._historical_symbols(events, identities)
        self.assertEqual(normalized.iloc[0]['Removed Ticker'], 'MNST')
        self.assertEqual(normalized.iloc[1]['Added Ticker'], 'HANS')

    def test_fresh_fetches_and_saved_snapshot_reconstruction(self):
        root = Path(__file__).resolve().parents[1]
        current = pd.read_csv(root / 'src/current_2026-11-26.csv', keep_default_na=False)
        history = pd.read_csv(root / 'src/historical.csv', keep_default_na=False)
        with TemporaryDirectory() as directory:
            output = Path(directory) / 'nested'
            with patch.object(r, 'fetch_nasdaq_companies', return_value=current) as fetch_current, patch.object(r, 'fetch_nasdaq_historical_components', return_value=history) as fetch_history, patch.object(r, 'datetime') as clock:
                clock.today.return_value = pd.Timestamp('2026-11-30')
                r.reconstruct(root / 'nasdaq100_rename.csv', output)
                fetch_current.assert_called_once_with()
                fetch_history.assert_called_once_with()
            self.assertEqual(len(list(output.glob('*.csv'))), 40)
            opening = pd.read_csv(output / 'members_2007.csv')
            self.assertEqual(len(opening), 100)
            self.assertNotIn('BKNG', opening.Ticker.tolist())
            fox = pd.read_csv(output / 'history_2019.csv')
            self.assertEqual(len(fox.loc[fox.ticker == 'FOXA']), 2)
            for file in output.glob('history_*.csv'):
                annual = pd.read_csv(file)
                self.assertEqual(annual.columns.tolist(), r.COLUMNS)
                self.assertTrue((annual.period_start_date < annual.period_end_date).all())
                self.assertTrue(set(annual.start_event_type) <= set(r.START_EVENT_TYPE))
                for _, periods in annual.groupby('ticker'):
                    ordered = periods.sort_values('period_start_date')
                    self.assertTrue(all(a <= b for a, b in zip(ordered.period_end_date, ordered.period_start_date.iloc[1:])))


if __name__ == '__main__':
    unittest.main()
