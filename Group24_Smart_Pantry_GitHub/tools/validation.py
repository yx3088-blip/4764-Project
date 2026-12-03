import argparse
import csv
import json
import math
import statistics
from pathlib import Path

FIELDS=['trial','scenario','lane','expected_delta_items','expected_events','observed_delta_items','observed_events','latency_ms','notes']


def trials():
    pattern=[('remove_one',-1),('return_one',1),('remove_two',-2),('return_two',2),
             ('small_touch',0),('small_drift',0),('offline_remove',-1),('offline_return',1),
             ('replay_acknowledged_event',0),('idle_10_seconds',0)]
    rows=[]
    for block in range(10):
        for scenario,delta in pattern:
            row={field:'' for field in FIELDS}
            row.update(trial=len(rows)+1,scenario=scenario,lane=block%3+1,
                       expected_delta_items=delta,expected_events=int(delta!=0))
            rows.append(row)
    return rows


def score(rows):
    if not rows:
        raise ValueError('No trials')
    correct=missed=extra=0
    latencies=[]
    for row in rows:
        if row.get('observed_delta_items','')=='' or row.get('observed_events','')=='':
            raise ValueError('Complete every observation before computing accuracy')
        expected=float(row['expected_delta_items'])
        actual=float(row['observed_delta_items'])
        events=float(row['observed_events'])
        expected_events=float(row['expected_events'])
        if not all(math.isfinite(x) for x in (expected,actual,events,expected_events)) or events<0 or events!=int(events):
            raise ValueError('Invalid observation')
        correct+=int(actual==expected and events==expected_events)
        missed+=max(0,expected_events-events)
        extra+=max(0,events-expected_events)
        if row.get('latency_ms','')!='':
            latency=float(row['latency_ms'])
            if not math.isfinite(latency) or latency<0:
                raise ValueError('Invalid latency')
            latencies.append(latency)
    result=dict(trials=len(rows),correct=correct,accuracy_percent=round(correct/len(rows)*100,2),
                missed_events=int(missed),extra_events=int(extra),latency_samples=len(latencies))
    if latencies:
        latencies.sort()
        result.update(latency_median_ms=statistics.median(latencies),latency_p95_ms=latencies[math.ceil(len(latencies)*.95)-1])
    return result


def main():
    parser=argparse.ArgumentParser(description='Physical validation worksheet and scoring')
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--template',type=Path)
    group.add_argument('--score',type=Path)
    args=parser.parse_args()
    if args.template:
        args.template.parent.mkdir(parents=True,exist_ok=True)
        with args.template.open('x',newline='',encoding='utf-8') as file:
            writer=csv.DictWriter(file,fieldnames=FIELDS)
            writer.writeheader();writer.writerows(trials())
        print('Created blank 100-trial worksheet:',args.template)
    else:
        with args.score.open(newline='',encoding='utf-8-sig') as file:
            print(json.dumps(score(list(csv.DictReader(file))),indent=2))


if __name__=='__main__':
    main()
