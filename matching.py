import hashlib
import json
import re
from collections import Counter
from difflib import SequenceMatcher
street_words = {'NORTH': 'N', 'SOUTH': 'S', 'EAST': 'E', 'WEST': 'W', 'STREET': 'ST', 'ROAD': 'RD', 'AVENUE': 'AVE', 'BOULEVARD': 'BLVD', 'DRIVE': 'DR', 'LANE': 'LN', 'COURT': 'CT', 'HIGHWAY': 'HWY', 'PARKWAY': 'PKWY', 'PLACE': 'PL', 'CIRCLE': 'CIR', 'SUITE': 'STE'}

def clean_text(value):
    if value is None:
        return ''
    text = str(value).upper().replace('&', ' AND ')
    return ' '.join(re.sub("[.,'’]", '', text).split())

def clean_street(value):
    words = clean_text(value).split()
    return ' '.join((street_words.get(word, word) for word in words))

def clean_zip(value):
    match = re.fullmatch('(\\d{5})(?:-?\\d{4})?', clean_text(value))
    return match.group(1) if match else ''

def clean_phone(value):
    digits = re.sub('\\D', '', clean_text(value))
    if len(digits) == 11 and digits.startswith('1'):
        digits = digits[1:]
    return digits if len(digits) == 10 else ''
weights = {'street': 45, 'name': 20, 'phone': 15, 'zip': 10, 'city': 5, 'state': 5}
street_words.update(NORTHWEST='NW', NORTHEAST='NE', SOUTHWEST='SW', SOUTHEAST='SE', PIKE='PK')
care = {'Short-Term Rehabilitation & Nursing': 'Skilled Nursing', 'Memory Support': 'Memory Care', 'Assisted Living': 'Assisted Living', 'Independent Living': 'Independent Living', 'Memory Care': 'Memory Care', 'Skilled Nursing': 'Skilled Nursing'}

def key(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:24]

def normalize(row, prefix=''):
    return dict(street=clean_street(row[prefix + 'street']), city=clean_text(row[prefix + 'city']), state=clean_text(row[prefix + 'state']), zip=clean_zip(row[prefix + 'zip']), name=re.sub('\\s*-\\s*', ' ', clean_text(row['name'])), phone=clean_phone(row.get('phone')))

def compare(x, y, r):
    hit = {k: bool(x[k] and x[k] == y[k]) for k in weights}
    fields = [k for k in hit if hit[k]]
    address = hit['street'] and (hit['city'] or hit['zip'])
    eligible = hit['state'] and (address or hit['phone'])
    if x['name'] and y['name']:
        hit['name'] = SequenceMatcher(None, x['name'], y['name']).ratio()
    return dict(row=r, score=round(sum((weights[k] * hit[k] for k in weights)), 1), fields=fields, eligible=eligible, address=address and hit['state'])

def new_record(w, parent):
    return dict(name=w['name'], billing_street=w['street'], billing_city=w['city'], billing_state=w['state'], billing_zip=w['zip'], phone=w['phone'], care_type=care[w['care_offerings'][0]], parent_id=parent, status='Active', note='Bellhaven website • ' + ', '.join(w['care_offerings']) + ' • ' + w['source_url'])

def flagged(r, reason):
    return dict(status='Needs Review', note=((r.get('note') or '') + '\n' + reason).strip())

def plan(accounts, sites):
    if not sites or len({s['source_url'] for s in sites}) != len(sites):
        raise ValueError('Incomplete website data')
    parent, = [r['account_id'] for r in accounts if r['name'] == 'Bellhaven Senior Living (Parent Account)']
    pool = [(r, normalize(r, 'billing_')) for r in accounts if not r['name'].endswith('(Parent Account)') and (not r.get('duplicate_of_account')) and (not r.get('chow_current_account'))]
    rankings = []
    usage = Counter()
    for w in sites:
        x = normalize(w)
        ranked = sorted([compare(x, y, r) for r, y in pool], key=lambda t: (not t['eligible'], -t['score'], t['row']['account_id']))
        hits = [t for t in ranked if t['eligible']]
        usage.update((t['row']['account_id'] for t in hits))
        rankings.append((w, hits, ranked[:max(1, len(hits))]))
    out = []

    def add(kind, reason, changes, r=None, w=None, candidates=None):
        aid = r['account_id'] if r else None
        p = dict(kind=kind, reason=reason, changes=changes, current=r, aid=aid, title=(w or r)['name'], site=w, candidates=candidates or [])
        p['id'] = key([kind, aid, w and w['source_url'], changes])
        out.append(p)
    for w, hits, evidence in rankings:
        if not hits:
            add('Create', 'No qualifying address or phone in the same state. Closest name shown for comparison only.', new_record(w, parent), None, w, evidence)
            continue
        top = hits[0]
        r = top['row']
        same = r['parent_id'] == parent
        exact = 'name' in top['fields']
        if usage[r['account_id']] > 1 or (len(hits) > 1 and (not (same and exact and top['address']))):
            reason = 'Conflicting candidates for ' + w['name'] + '. Verify ownership before moving any account.'
            add('Ambiguous', reason, flagged(r, reason) if r['status'] == 'Active' else {}, r, w, evidence)
            continue
        for other in hits[1:]:
            loser = other['row']
            if other['address'] and 'name' in other['fields'] and ('phone' in top['fields']) and ('phone' not in other['fields']) and (loser['parent_id'] == parent) and (loser['care_type'] == r['care_type']) and (loser.get('lifetime_revenue') == 0) and (loser.get('outstanding_ar') == 0) and (usage[loser['account_id']] == 1):
                add('Duplicate', 'Same owner, name, address and care. Keep the account with the published phone.', dict(status='Inactive', duplicate_of_account=r['account_id']), loser, w, evidence)
        if not top['address'] and (not (exact and 'city' in top['fields'] and ('zip' in top['fields']))):
            reason = 'Phone match without sufficient address evidence. Verify identity.'
            add('Ambiguous', reason, flagged(r, reason) if r['status'] == 'Active' else {}, r, w, evidence)
            continue
        if not same and any((not isinstance(r.get(field), (int, float)) or r[field] < 0 for field in ('lifetime_revenue', 'outstanding_ar'))):
            reason = 'Missing or invalid financial balances. Verify before changing ownership.'
            add('Ambiguous', reason, flagged(r, reason) if r['status'] == 'Active' else {}, r, w, evidence)
            continue
        if not same and r['lifetime_revenue'] > 0 and (r['outstanding_ar'] > 0):
            add('CHOW', 'Create under Bellhaven. On the old account set only chow_current_account to the new ID.', new_record(w, parent), r, w, evidence)
            continue
        changes = {}
        if not same:
            changes['parent_id'] = parent
        if not exact:
            changes['name'] = w['name']
        if top['address'] and 'phone' in top['fields'] and ('zip' not in top['fields']) and exact:
            changes['billing_zip'] = w['zip']
        if r['status'] == 'Inactive' and exact and top['address']:
            changes['status'] = 'Active'
        kind = 'Reparent' if not same else 'Update' if changes else 'Matched'
        reason = 'Street and local geography agree.' if top['address'] else 'Name, phone and locality agree. Retain mailing address.'
        if len(hits) > 1:
            reason += ' Shared address. Prefer exact name and existing owner. Other tenants remain separate.'
        if not same:
            reason += ' No open AR with revenue history. Move directly to Bellhaven.'
        if not exact:
            reason += ' Check the name change against the published services.'
        add(kind, reason, changes, r, w, evidence)
    for r, _ in pool:
        if r['parent_id'] == parent and (not usage[r['account_id']]) and (r['status'] == 'Active'):
            reason = 'Absent from the Bellhaven directory and featured locations. Confirm ownership before outreach.'
            add('Unlisted', reason, flagged(r, reason), r)
    return out
