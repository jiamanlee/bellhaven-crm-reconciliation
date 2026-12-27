"""Single-workspace, local review. CRM mutations require a recorded approval."""
import json
import os
import secrets
import sqlite3
import sys
import threading
import webbrowser
from pathlib import Path
from contextlib import closing
from flask import Flask, request, render_template, redirect, abort, flash
from matching import plan
from sources import CRM, scrape
folder = Path(__file__).resolve().parent / 'private'
app = Flask(__name__)
app.secret_key = secrets.token_bytes(32)
csrf = secrets.token_urlsafe()
crm = None
lock = threading.Lock()

def db():
    folder.mkdir(exist_ok=True)
    con = sqlite3.connect(folder / 'review.sqlite', timeout=50)
    con.row_factory = sqlite3.Row
    con.executescript('\n    CREATE TABLE IF NOT EXISTS snapshot(id INTEGER PRIMARY KEY, sites TEXT, accounts TEXT, stamp TEXT);\n    CREATE TABLE IF NOT EXISTS log(id TEXT PRIMARY KEY, item TEXT, state TEXT, stamp TEXT, target TEXT);\n    ')
    return con

def save(c, sites, accounts):
    items = plan(accounts, sites)
    c.execute("REPLACE INTO snapshot VALUES(1,?,?,datetime('now'))", (json.dumps(sites), json.dumps(accounts)))
    c.commit()
    return items

def load(c):
    row = c.execute('SELECT * FROM snapshot').fetchone()
    if not row:
        raise RuntimeError('Run sync first.')
    return (json.loads(row['sites']), json.loads(row['accounts']), row['stamp'])

def queue(c):
    sites, accounts, stamp = load(c)
    history = [dict(r) for r in c.execute('SELECT * FROM log ORDER BY stamp DESC,rowid DESC')]
    for h in history:
        h['item'] = json.loads(h['item'])
    done = {h['id'] for h in history}
    items = plan(accounts, sites)
    pending = [p for p in items if p['changes'] and p['id'] not in done]
    priority = ['Reparent', 'Ambiguous', 'CHOW', 'Duplicate', 'Update', 'Create', 'Unlisted']
    pending.sort(key=lambda p: priority.index(p['kind']))
    return (pending, history, items, stamp)

def sync(api):
    sites = scrape()
    with closing(db()) as c:
        c.execute('BEGIN IMMEDIATE')
        accounts = api.accounts()
        if c.execute('SELECT 1 FROM snapshot').fetchone():
            check_owner(load(c)[1], accounts)
        save(c, sites, accounts)
        print(len(accounts), 'accounts •', len(sites), 'locations •', len(queue(c)[0]), 'pending')

def check_owner(old, new):

    def parent(rows):
        return {r['account_id'] for r in rows if r['name'].endswith('(Parent Account)')}
    if not parent(old) or parent(old) != parent(new):
        raise RuntimeError('Parent IDs changed. Check your workspace.')

def matches(row, values):
    return all((row.get(k) == v for k, v in values.items()))

def record(c, p, state, target=''):
    c.execute("REPLACE INTO log VALUES(?,?,?,datetime('now'),?)", (p['id'], json.dumps(p), state, target))
    c.commit()

def finish(c, api, p, sites):
    rows = api.accounts()
    check_owner(load(c)[1], rows)
    indexed = {r['account_id']: r for r in rows}
    aid, changes = (p['aid'], p['changes'])
    target = aid
    if p['kind'] in ('Create', 'CHOW'):
        found = [r for r in rows if matches(r, changes)]
        if len(found) != 1:
            raise RuntimeError('Cannot verify a unique new account. Inspect CRM. No automatic POST retry.')
        target = found[0]['account_id']
        if p['kind'] == 'CHOW':
            old = indexed[aid]
            if old.get('chow_current_account') != target:
                if old != p['current'] or target == aid:
                    raise RuntimeError('Old account changed. Stop and inspect CHOW.')
                api.patch(aid, {'chow_current_account': target})
                rows = api.accounts()
            after = next((r for r in rows if r['account_id'] == aid))
            preserved = {k: v for k, v in p['current'].items() if k not in ('updated_at', 'chow_current_account')}
            if after['chow_current_account'] != target or not matches(after, preserved):
                raise RuntimeError('Verify CHOW in CRM.')
    elif not matches(indexed[aid], changes):
        raise RuntimeError('PATCH not verified. Check the CRM before retrying.')
    save(c, sites, rows)
    record(c, p, 'Verified', target)
    return 'Verified in CRM • ' + p['title'] + ' • ' + target

def decide(c, api, pid, action):
    c.execute('BEGIN IMMEDIATE')
    pending, history, _, _ = queue(c)
    sites, before, _ = load(c)
    stalled = next((h['item'] for h in history if h['state'] == 'Checking'), None)
    if stalled:
        if action == 'recover' and pid == stalled['id'] and api:
            return finish(c, api, stalled, sites)
        raise RuntimeError('Verify the interrupted write first.')
    p = next((x for x in pending if x['id'] == pid), None)
    if not p:
        raise RuntimeError('Already decided or changed. Reload.')
    if action == 'reject':
        record(c, p, 'Rejected')
        return 'Rejected locally • No CRM change'
    if action != 'approve' or not api:
        raise RuntimeError('Connect the CRM first.')
    rows = api.accounts()
    check_owner(before, rows)
    fresh = next((x for x in plan(rows, sites) if x['id'] == pid), None)
    if fresh != p:
        save(c, sites, rows)
        raise RuntimeError('Evidence changed. Review the refreshed queue.')
    record(c, p, 'Checking')
    try:
        if p['kind'] in ('Create', 'CHOW'):
            api.create(p['changes'])
        else:
            api.patch(p['aid'], p['changes'])
    except RuntimeError as e:
        if any((f'HTTP {n}' in str(e) for n in (400, 401, 403, 404, 422))):
            c.execute('DELETE FROM log WHERE id=?', (pid,))
            c.commit()
        raise
    return finish(c, api, p, sites)

@app.before_request
def guard():
    if request.host not in ('127.0.0.1:8765', 'localhost:8765', 'localhost'):
        abort(403)
    if request.method == 'POST' and request.form.get('csrf') != csrf:
        abort(403)

@app.after_request
def secure(response):
    response.headers.update({'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer'})
    return response

@app.route('/', methods=['GET', 'POST'])
def home():
    global crm
    with lock, closing(db()) as c:
        if request.method == 'POST':
            action = request.form['action']
            try:
                if action == 'connect':
                    client = CRM(request.form['token'])
                    sites, old, _ = load(c)
                    rows = client.accounts()
                    check_owner(old, rows)
                    save(c, sites, rows)
                    crm = client
                    flash('Connected • CRM refreshed')
                elif action == 'refresh':
                    if not crm:
                        raise RuntimeError('Connect first.')
                    sync(crm)
                    flash('Website and CRM refreshed')
                else:
                    flash(decide(c, crm, request.form['id'], action))
            except RuntimeError as e:
                flash(str(e))
            except Exception as e:
                flash(type(e).__name__ + ' • Check connection and CRM state. Do not repeat a create.')
            return redirect('/')
        pending, history, items, stamp = queue(c)
        selected = next((r for r in pending if r['id'] == request.args.get('id')), pending[0] if pending else None)
        return render_template('index.html', p=selected, pending=pending, history=history, items=items, stalled=next((h for h in history if h['state'] == 'Checking'), None), connected=bool(crm), csrf=csrf, stamp=stamp)
if __name__ == '__main__':
    command = sys.argv[1] if len(sys.argv) > 1 else 'serve'
    if os.getenv('CRM_TOKEN'):
        crm = CRM(os.environ['CRM_TOKEN'])
    if command == 'sync':
        if not crm:
            from getpass import getpass
            crm = CRM(getpass('CRM token: '))
        sync(crm)
    elif command == 'preview':
        with closing(db()) as c:
            if not c.execute('SELECT 1 FROM snapshot').fetchone():
                save(c, *[json.loads((folder / (name + '.json')).read_text()) for name in ('locations', 'accounts')])
            print(len(queue(c)[0]), 'pending')
    elif command == 'serve':
        with closing(db()) as c:
            ready = c.execute('SELECT 1 FROM snapshot').fetchone()
        if not ready:
            if not crm:
                from getpass import getpass
                crm = CRM(getpass('CRM token: '))
            sync(crm)
        from werkzeug.serving import make_server
        server = make_server('127.0.0.1', 8765, app)
        print('Review at http://127.0.0.1:8765 • Ctrl+C to stop')
        webbrowser.open('http://127.0.0.1:8765')
        server.serve_forever()
