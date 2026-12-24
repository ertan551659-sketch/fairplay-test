"""check.py old new: stops the update when the new card list looks wrong. The old list then stays online."""
import json, sys, datetime as dt
old, new = (json.load(open(p)) for p in sys.argv[1:3])
if new['asOf'] != dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%d'): sys.exit('STOP: the new list is not from today')
if any(len(new[k]) < 0.95 * len(old[k]) for k in ('rows', 'teams')): sys.exit('STOP: the new list is much smaller than the old one, nothing was published')
print('checks ok:', len(old['rows']), '->', len(new['rows']), 'rows')
