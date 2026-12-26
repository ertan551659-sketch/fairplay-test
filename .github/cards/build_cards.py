"""Official yellow and red cards since 1 July 2026, for the Lists page while a fan list is still empty.
Run: python3 -I live/cards/build_cards.py   -> writes live/cards.json (copy it to site/). Finished matches are kept in cache.json,
so a later run only asks API-Football for new matches (a full first run is about 250 requests; the plan allows 7500 a day)."""
import html, json, os, re, sys, time, urllib.error, urllib.request, collections, datetime as dt
from concurrent.futures import ThreadPoolExecutor
here = os.path.dirname(os.path.abspath(__file__)); live = os.path.dirname(here)
KEY = os.environ.get('APIFOOTBALL_KEY') or next((l.split('=', 1)[1].strip().strip('"\'') for f in [os.path.join(live, '..', '.env')] if os.path.exists(f) for l in open(f) if l.startswith('APIFOOTBALL_KEY')), '')
START = '2026-07-01'
LEAGUES = os.path.join(here, 'leagues.json')  # only in the copy that runs in GitHub Actions; made with --export
if os.path.exists(LEAGUES):
    j = json.load(open(LEAGUES)); TOP, SECOND, INTL, CUP = ({int(a): b for a, b in d.items()} for d in j['blocks']); PLACE = {n: tuple(v) for n, v in j['place'].items()}
else:
    ts = open(os.path.join(live, 'functions/af-sync/teams.ts')).read()
    block = lambda n: {int(a): b for a, b in re.findall(r"(\d+): ['\"](.+?)['\"],", re.search(r'export const ' + n + r'[^{]*\{(.*?)\n\};', ts, re.S)[1])}
    TOP, SECOND, INTL, CUP = (block(n) for n in ('LEAGUES', 'SECOND', 'CONTINENTAL', 'CUPS'))
    sql = ''.join(open(os.path.join(live, 'migrations', f)).read() for f in ('006_fair_list.sql', '007_more_leagues.sql'))
    PLACE = {n: (c, k) for c, k, names in re.findall(r"\((null|'[A-Z]{2}'),'([A-Z]{2})','([^']+)'\)", sql) for n in names.split('|')}
WHY = {'argument': 'dissent', 'dissent': 'dissent', 'time wasting': 'time', 'simulation': 'dive', 'violent conduct': 'aggr', 'fight': 'aggr'}
def get(p):
    for i in range(6):
        wait = 3 * (i + 1)
        try:
            j = json.load(urllib.request.urlopen(urllib.request.Request('https://v3.football.api-sports.io/' + p, headers={'x-apisports-key': KEY}), timeout=40))
            if not j['errors']: return j['response']
            err = j['errors']
            if 'rateLimit' in err: wait = 25
        except urllib.error.HTTPError as e:
            err = f'HTTP {e.code}'
            if e.code == 429: wait = 25  # too many requests in this minute
        except Exception as e: err = type(e).__name__
        time.sleep(wait)
    sys.exit(f'API-Football did not answer: {str(err)[:200]}')
def cards(events, skip):
    """One match: {player: [yellow, red, reasons]}. A second yellow counts as one red, not as two yellows and a red."""
    by = collections.defaultdict(list)
    for e in events:
        if e['type'] == 'Card' and e['player']['id'] and e['player']['id'] not in skip: by[(e['player']['id'], e['player']['name'], e['team']['id'])].append((e['detail'] or '', (e['comments'] or '').strip().lower()))
    out = {}
    for k, v in by.items():
        y = sum('yellow' in d.lower() and 'second' not in d.lower() for d, _ in v); r = int(any('red' in d.lower() or 'second' in d.lower() for d, _ in v) or y > 1)
        out[k] = [0 if y > 1 else y, r, [WHY[c] for _, c in v if c in WHY]]
    return out
def on_pitch(m):
    """Minutes from the line-ups, substitutions and red cards, for matches where the source gives no player minutes."""
    end = 120 if m['fixture']['status']['short'] in ('AET', 'PEN') and (m['fixture']['status']['elapsed'] or 0) > 90 else 90
    out = {}; on = {}
    if len(m['lineups']) != 2 or any(len(l.get('startXI') or []) != 11 for l in m['lineups']): return {}
    for l in m['lineups']:
        for x in l['startXI']:
            if x['player']['id']: on[x['player']['id']] = 0; out[x['player']['id']] = [x['player']['name'], l['team']['id'], 0, x['player']['pos'] or '', 0, 0, []]
    bench = {x['player']['id']: (x['player'], l['team']['id']) for l in m['lineups'] for x in l.get('substitutes') or [] if x['player']['id']}
    booked = set()
    for e in sorted(m['events'], key=lambda e: (e['time']['elapsed'] or 0, e['time']['extra'] or 0)):
        t = min(e['time']['elapsed'] or 0, end); a, b = e['player']['id'], (e.get('assist') or {}).get('id'); d = (e['detail'] or '').lower()
        if e['type'] == 'subst':
            if a not in on and b in on: a, b = b, a  # some matches name the two players the other way round
            if a in on: out[a][2] = max(1, t - on.pop(a))
            if b and b not in out and b in bench: q, tid = bench[b]; on[b] = min(t, end - 1); out[b] = [q['name'], tid, 0, q['pos'] or '', 0, 0, []]
        elif e['type'] == 'Card' and a in on and ('red' in d or 'second' in d or a in booked): out[a][2] = max(1, t - on.pop(a))
        elif e['type'] == 'Card': booked.add(a)
    for i, t in on.items(): out[i][2] = end - t
    return out
def main():
    cf = os.path.join(here, 'cache.json'); C = json.load(open(cf)) if os.path.exists(cf) else {}
    with ThreadPoolExecutor(5) as ex:
        L = [i for i in (*TOP, *SECOND, *INTL, *CUP)]
        fx = dict(zip(L, ex.map(lambda i: get(f'fixtures?league={i}&season=2026'), L)))
        top = {t['id'] for i in TOP for f in fx[i] for t in f['teams'].values()}
        info = {f['fixture']['id']: (i, f['fixture']['date']) for i in L for f in fx[i]
                if f['fixture']['status']['short'] in ('FT', 'AET', 'PEN') and f['fixture']['date'][:10] >= START and (i not in CUP or top & {t['id'] for t in f['teams'].values()})}
        no_min = lambda m: 'e' not in m and not any(p[2] for p in m['p'].values())  # stored before on_pitch existed
        need = [i for i in info if str(i) not in C or no_min(C[str(i)])]; parts = [need[i:i + 20] for i in range(0, len(need), 20)]
        for part in ex.map(lambda p: get('fixtures?ids=' + '-'.join(map(str, p))), parts):
            for m in part:
                skip = {l['coach']['id'] for l in m['lineups'] if l.get('coach')}
                P = {}
                for t in m['players']:
                    for p in t['players']:
                        g = p['statistics'][0]['games']
                        if g['minutes']: P[p['player']['id']] = [p['player']['name'], t['team']['id'], g['minutes'], g['position'], 0, 0, []]
                if not P: P = on_pitch(m)
                for (pid, name, tid), (y, r, why) in cards(m['events'], skip).items():
                    q = P.setdefault(pid, [name, tid, 0, '', 0, 0, []]); q[4:] = [y, r, why]
                C[str(m['fixture']['id'])] = {'t': {t['id']: t['name'] for t in m['teams'].values()}, 'p': P, 'e': 1}
    json.dump(C, open(cf, 'w'), ensure_ascii=False, separators=(',', ':'))
    C = json.load(open(cf))  # same key types for new and stored matches
    now = dt.datetime.now(dt.timezone.utc); days = [7, 30, 90, 365]
    R, T, home, games, played = {}, {}, {}, {}, {}
    for i in TOP:  # only clubs of the top leagues get a country; the Lists page shows no others
        for f in fx[i]:
            for t in f['teams'].values(): home[t['id']] = PLACE[TOP[i]][0].strip("'")
    for fid, (lg, date) in sorted(info.items(), key=lambda a: a[1][1]):
        m = C.get(str(fid)); c, k = PLACE[{**TOP, **SECOND, **INTL, **CUP}[lg]]
        if not m: continue
        T.update({int(a): b for a, b in m['t'].items()}); age = (now - dt.datetime.fromisoformat(date)).total_seconds() / 86400
        g = games.setdefault(c.strip("'") if c != 'null' else 'intl-' + k.strip("'"), [0] * 4); g[:] = [n + (age <= d) for n, d in zip(g, days)]
        for tid in m['t']: w = played.setdefault(int(tid), [0] * 4); w[:] = [n + (age <= d) for n, d in zip(w, days)]  # matches of each team
        for pid, (name, tid, mins, pos, y, r, why) in m['p'].items():
            if str(tid) not in m['t']: continue  # wrong team id in the source
            place = c.strip("'") if c != 'null' else 'intl-' + k.strip("'")
            q = R.setdefault((pid, tid, place), {'n': name, 'pos': collections.Counter(), 's': [[0, 0, 0, 0, collections.Counter()] for _ in days]}); q['n'] = name if mins or not q['n'] else q['n']; q['pos'][pos] += 1
            for d, s in zip(days, q['s']):
                if age <= d: s[0] += y; s[1] += r; s[2] += mins; s[3] += 1; s[4].update(why)
    rows = []
    for (pid, tid, place), q in R.items():
        yr = q['s'][3]
        if not (yr[0] or yr[1]) and yr[2] < 450: continue
        rows.append([int(pid), html.unescape(q['n']), tid, place, int(q['pos'].most_common(1)[0][0] == 'G')] + [s[:4] + ([list(s[4].most_common(1)[0])] if s[4] else []) if s[3] else 0 for s in q['s']])
    used = {r[2] for r in rows}
    out = {'asOf': now.strftime('%Y-%m-%d'), 'from': START, 'games': games, 'teams': {t: [html.unescape(n), home.get(t, ''), played[t]] for t, n in T.items() if t in used}, 'rows': rows}
    p = os.environ.get('CARDS_OUT') or os.path.join(live, 'cards.json'); json.dump(out, open(p, 'w'), ensure_ascii=False, separators=(',', ':'))
    print(len(info), 'matches,', len(need), 'new,', sum(1 for i in info if str(i) not in C), 'missing,', len(rows), 'rows,', len(out['teams']), 'teams,', os.path.getsize(p) // 1024, 'KB')
if '--export' in sys.argv:  # copy for GitHub Actions: this file and the league list, no keys
    d = sys.argv[sys.argv.index('--export') + 1]; os.makedirs(d, exist_ok=True)
    json.dump({'blocks': [TOP, SECOND, INTL, CUP], 'place': PLACE}, open(os.path.join(d, 'leagues.json'), 'w'), ensure_ascii=False, indent=1)
    open(os.path.join(d, 'build_cards.py'), 'w').write(open(os.path.abspath(__file__)).read())
elif not KEY: sys.exit('STOP: no API-Football key')
else: main()
