import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pantry.apple_health import parse_apple_health, save_apple_health_cache


def main():
    parser = argparse.ArgumentParser(description='Import Apple Health export.zip / export.xml into local Smart Pantry cache')
    parser.add_argument('--input', required=True, type=Path, help='Path to Apple Health export.zip or export.xml')
    parser.add_argument('--output', type=Path, default=ROOT / 'data' / 'apple_health.json', help='Destination JSON cache path')
    parser.add_argument('--days', type=int, default=90, help='Number of recent days to keep (default 90)')
    args = parser.parse_args()

    summary = parse_apple_health(args.input, days=args.days)
    save_apple_health_cache(args.output, summary)
    latest_day = summary['date_range'][1]
    latest = summary['days'][latest_day]['today']
    print(f"Imported {summary['days_count']} days ({summary['date_range'][0]} -> {latest_day}) from {summary['source_name']}")
    print(f"Saved cache to: {args.output}")
    print(
        f"Latest ({latest_day}): RHR={latest['resting_hr_bpm']} bpm, HRV={latest['hrv_ms']} ms, "
        f"SpO2={latest['spo2_pct']}%, TempΔ={latest['wrist_temp_delta_c']:+.2f}°C, "
        f"Steps={latest['steps']}, Active={latest['active_kcal']} kcal, Basal={latest['basal_kcal']} kcal, "
        f"Weight={latest['weight_kg']} kg, Sleep={latest['sleep_hours']}h"
    )


if __name__ == '__main__':
    main()
