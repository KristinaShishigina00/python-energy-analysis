import json
import argparse
from pathlib import Path
import pandas as pd

here = Path(__file__).resolve().parent
root = here
parser = argparse.ArgumentParser(description='Независимая проверка результатов через pandas')
parser.add_argument('--data', type=Path, default=root / 'data/household_power_consumption.txt')
parser.add_argument('--results', type=Path, default=root / 'results')
args = parser.parse_args()
summary = json.loads((args.results / 'summary.json').read_text(encoding='utf-8'))
df = pd.read_csv(args.data, sep=';', na_values=['?', ''])
cols = list(summary['analysis']['means'])
valid = df.dropna(subset=cols)
corr = valid[cols].corr()['Global_active_power']
mean = valid[cols].mean()
correlation_error = max(abs(corr[k] - v) for k, v in summary['analysis']['correlations_with_power'].items())
mean_error = max(abs(mean[k] - v) for k, v in summary['analysis']['means'].items())
assert len(df) == summary['stats']['rows']
assert len(valid) == summary['stats']['valid']
assert correlation_error < 1e-9
assert mean_error < 1e-8
stamps = pd.to_datetime(df.Date + ' ' + df.Time, format='%d/%m/%Y %H:%M:%S')
assert (stamps.diff().dropna() == pd.Timedelta(minutes=1)).all()
assert stamps.is_unique
hour = valid.groupby(valid.Time.str[:2].astype(int)).Global_active_power.mean()
hour_error = max(abs(hour[i] - summary['stats']['hour_sum'][i] / n)
                 for i, n in enumerate(summary['stats']['hour_count']))
assert hour_error < 1e-9
check = {'implementation': 'pandas independent full-table check',
         'pandas_version': pd.__version__, 'rows': len(df), 'valid': len(valid),
         'max_correlation_abs_error': correlation_error,
         'max_mean_abs_error': mean_error, 'max_hour_mean_abs_error': hour_error,
         'unique_timestamps': True, 'constant_one_minute_step': True,
         'first': str(stamps.iloc[0]), 'last': str(stamps.iloc[-1])}
(args.results / 'independent_check.json').write_text(json.dumps(check, indent=2), encoding='utf-8')
print(json.dumps(check, indent=2))
print('hour minimum:', hour.idxmin(), hour.min(), 'maximum:', hour.idxmax(), hour.max())
print(pd.read_csv(args.results / 'monthly.csv').to_string(index=False))
