"""Shared ledger with serialized writers and transactional SQLite readers.

Use DELETE journaling on shared storage. Live reads require coherent SQLite
byte-range locking across hosts. Use a quiescent snapshot if unavailable.
"""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
import time
import uuid

DEFAULT_HOME = Path("/nfs/home/share/perf-explore")
STATUSES = ('running', 'completed', 'promising', 'rejected', 'blocked')
TABLES = ('papers', 'runs', 'iterations', 'events', 'imports')

SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE papers (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, local_path TEXT, insight TEXT NOT NULL DEFAULT '',
 subsystem TEXT NOT NULL DEFAULT '', survey_status TEXT NOT NULL DEFAULT 'unreviewed',
 metadata_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE runs (
 id TEXT PRIMARY KEY, paper_id TEXT REFERENCES papers(id), parent_id TEXT REFERENCES runs(id),
 title TEXT NOT NULL, goal TEXT NOT NULL DEFAULT '', bottleneck TEXT NOT NULL DEFAULT '',
 hypothesis TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'running'
 CHECK(status IN ('running','completed','promising','rejected','blocked')),
 root_cause TEXT NOT NULL DEFAULT '', lessons TEXT NOT NULL DEFAULT '', worktree TEXT,
 artifact_path TEXT, log_path TEXT, metrics_json TEXT NOT NULL DEFAULT '{}',
 provenance_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE iterations (
 id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), parent_id TEXT REFERENCES iterations(id),
 variant TEXT NOT NULL DEFAULT '', hypothesis TEXT NOT NULL, expected_observation TEXT NOT NULL DEFAULT '',
 bottleneck TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'running'
 CHECK(status IN ('running','completed','promising','rejected','blocked')),
 root_cause TEXT NOT NULL DEFAULT '', lessons TEXT NOT NULL DEFAULT '', worktree TEXT,
 artifact_path TEXT, log_path TEXT, metrics_json TEXT NOT NULL DEFAULT '{}',
 evidence_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE events (
 seq INTEGER PRIMARY KEY AUTOINCREMENT, entity TEXT NOT NULL, entity_id TEXT NOT NULL,
 action TEXT NOT NULL, payload_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE imports (
 id TEXT PRIMARY KEY, root TEXT NOT NULL, started_at TEXT NOT NULL,
 finished_at TEXT, counts_json TEXT NOT NULL DEFAULT '{}', errors_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX iterations_run ON iterations(run_id);
CREATE INDEX runs_status ON runs(status);
PRAGMA user_version=2;
COMMIT;
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def home_path(value=None):
    return Path(value or os.environ.get('PERF_EXPLORE_HOME', DEFAULT_HOME)).expanduser().resolve()


def database_path(home=None, db=None):
    return Path(db or os.environ.get('PERF_EXPLORE_DB') or home_path(home) / 'exploration.sqlite3').expanduser().resolve()


def shared_dir(path):
    path = Path(path)
    if not path.exists():
        missing = []
        cursor = path
        while not cursor.exists():
            missing.append(cursor)
            cursor = cursor.parent
        for directory in reversed(missing):
            directory.mkdir(exist_ok=True)
            directory.chmod(0o2770)
    if not path.is_dir():
        raise ValueError(f'Not a directory: {path}')
    return path


class Store:
    def __init__(self, home=None, db=None, timeout=30):
        self.home = home_path(home)
        self.path = database_path(self.home, db)
        self.lock = self.path.with_name(self.path.name + '.lock')
        self.timeout = timeout

    @contextmanager
    def connect(self, readonly=False):
        if readonly:
            if not self.path.is_file():
                raise ValueError(f'Ledger not found: {self.path}. Check host, mount and --db before init.')
            try:
                with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True,
                                             timeout=self.timeout)) as conn:
                    conn.row_factory = sqlite3.Row
                    conn.execute('PRAGMA query_only=ON')
                    conn.execute('PRAGMA temp_store=MEMORY')
                    # Pin one snapshot across all tables in a query or dashboard poll.
                    conn.execute('BEGIN')
                    if conn.execute('PRAGMA journal_mode').fetchone()[0] != 'delete':
                        raise ValueError('Expected a DELETE journal ledger. Use a consistent snapshot under ~/.tmp.')
                    version = conn.execute('PRAGMA user_version').fetchone()[0]
                    if version != 2:
                        raise ValueError(f'Unsupported database schema: {version}')
                    yield conn
            except sqlite3.OperationalError as exc:
                raise ValueError(f'Cannot read {self.path}: {exc}. Check mount and SQLite locks, '
                                 'or use a consistent snapshot under ~/.tmp.') from exc
            return

        shared_dir(self.home)
        shared_dir(self.path.parent)
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                self.lock.mkdir(mode=0o770)
                self.lock.chmod(0o770)
                break
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f'Database lock held: {self.lock}; inspect owner.json; no automatic lock stealing')
                time.sleep(0.05)
        conn = None
        try:
            owner = self.lock / 'owner.json'
            owner.write_text(encode(dict(host=socket.gethostname(), pid=os.getpid(), since=now())))
            owner.chmod(0o660)
            conn = sqlite3.connect(self.path, timeout=self.timeout)
            conn.row_factory = sqlite3.Row
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('PRAGMA temp_store=MEMORY')
            conn.execute('PRAGMA journal_mode=DELETE')
            conn.execute('PRAGMA synchronous=FULL')
            version = conn.execute('PRAGMA user_version').fetchone()[0]
            if version == 0:
                if conn.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]:
                    raise ValueError('Refusing to initialize an unrelated database')
                conn.executescript(SCHEMA)
            elif version != 2:
                raise ValueError(f'Unsupported database schema: {version}')
            for table in ('papers', 'runs', 'iterations'):
                conn.execute(f'CREATE INDEX IF NOT EXISTS {table}_updated ON {table}(updated_at)')
            self.path.chmod(0o660)
            with conn:
                yield conn
        finally:
            if conn is not None:
                conn.close()
            (self.lock / 'owner.json').unlink(missing_ok=True)
            self.lock.rmdir()

    def put(self, table, values, conn=None):
        if conn is None:
            with self.connect() as transaction:
                return self.put(table, values, conn=transaction)
        if table not in ('papers', 'runs', 'iterations'):
            raise ValueError('Invalid record type')
        values = dict(values)
        values.setdefault('id', uuid.uuid4().hex)
        for key in list(values):
            if key.endswith('_json') and not isinstance(values[key], str):
                values[key] = encode(values[key])
            elif key.endswith('_json'):
                encode(json.loads(values[key]))
        for key in ('local_path', 'worktree', 'artifact_path', 'log_path'):
            if values.get(key):
                values[key] = str(Path(values[key]).expanduser().resolve())
        if values.get('status') and values['status'] not in STATUSES:
            raise ValueError(f'Invalid status: {values["status"]}')
        columns = {r['name'] for r in conn.execute(f'PRAGMA table_info({table})')}
        if set(values) - columns:
            raise ValueError(f'Unknown fields: {sorted(set(values) - columns)}')
        previous = conn.execute(f'SELECT * FROM {table} WHERE id=?', (values['id'],)).fetchone()
        if previous and all(previous[k] == v for k, v in values.items()):
            return dict(previous)
        if previous and table == 'iterations' and values.get('run_id', previous['run_id']) != previous['run_id']:
            raise ValueError('Iteration cannot move between runs')
        parent = values.get('parent_id')
        if parent:
            if table not in ('runs', 'iterations'):
                raise ValueError('Parent unsupported')
            seen = {values['id']}
            cursor = parent
            while cursor:
                if cursor in seen:
                    raise ValueError('Lineage cycle')
                seen.add(cursor)
                row = conn.execute(f'SELECT * FROM {table} WHERE id=?', (cursor,)).fetchone()
                if row is None:
                    raise ValueError(f'Unknown parent: {cursor}')
                if table == 'iterations' and row['run_id'] != values.get('run_id', previous['run_id'] if previous else None):
                    raise ValueError('Iteration parent must belong to same run')
                cursor = row['parent_id']
        values = {**dict(previous), **values} if previous else values
        values['updated_at'] = now()
        if not previous:
            values.setdefault('created_at', values['updated_at'])
        fields = list(values)
        updates = [k for k in fields if k not in ('id', 'created_at')]
        conn.execute(f'INSERT INTO {table} ({",".join(fields)}) VALUES ({",".join("?" for _ in fields)}) '
                     + 'ON CONFLICT(id) DO UPDATE SET ' + ','.join(f'{k}=excluded.{k}' for k in updates),
                     [values[k] for k in fields])
        row = dict(conn.execute(f'SELECT * FROM {table} WHERE id=?', (values['id'],)).fetchone())
        conn.execute('INSERT INTO events(entity,entity_id,action,payload_json,created_at) VALUES(?,?,?,?,?)',
                     (table, row['id'], 'update' if previous else 'create', encode(row), now()))
        return row

    def show(self, table, key):
        if table not in TABLES:
            raise ValueError('Invalid table')
        with self.connect(readonly=True) as conn:
            row = conn.execute(f'SELECT * FROM {table} WHERE {"seq" if table == "events" else "id"}=?', (key,)).fetchone()
            if row is None:
                raise ValueError(f'Unknown {table} record: {key}')
            return dict(row)

    def list(self, table, limit=100, offset=0, run=None, status=None, subsystem=None):
        if table not in TABLES or not 1 <= limit <= 1000 or offset < 0:
            raise ValueError('Invalid table or page (limit 1..1000)')
        clauses, args = [], []
        filters = dict(run_id=run, status=status, subsystem=subsystem)
        with self.connect(readonly=True) as conn:
            columns = {r['name'] for r in conn.execute(f'PRAGMA table_info({table})')}
            for field, value in filters.items():
                if value is not None:
                    if field not in columns:
                        raise ValueError(f'{table} does not support {field}')
                    clauses.append(f'{field}=?')
                    args.append(value)
            where = (' WHERE ' + ' AND '.join(clauses)) if clauses else ''
            order = 'seq' if table == 'events' else 'started_at' if table == 'imports' else 'updated_at'
            return [dict(r) for r in conn.execute(f'SELECT * FROM {table}{where} ORDER BY {order} DESC LIMIT ? OFFSET ?', (*args, limit, offset))]

    def search(self, query, limit=50, offset=0):
        if not 1 <= limit <= 1000 or offset < 0:
            raise ValueError('Invalid search page')
        result = {}
        with self.connect(readonly=True) as conn:
            for table in ('papers', 'runs', 'iterations'):
                columns = [r['name'] for r in conn.execute(f'PRAGMA table_info({table})') if r['type'] == 'TEXT']
                clauses = ' OR '.join(f'instr(lower(coalesce({c},"")),lower(?))>0' for c in columns)
                result[table] = [dict(r) for r in conn.execute(f'SELECT * FROM {table} WHERE {clauses} ORDER BY updated_at DESC LIMIT ? OFFSET ?',
                    (*([query] * len(columns)), limit, offset))]
        return result

    def stats(self):
        with self.connect(readonly=True) as conn:
            counts = {t: conn.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in TABLES}
            return dict(database=str(self.path), home=str(self.home), counts=counts,
                        revision=conn.execute('SELECT coalesce(max(seq),0) FROM events').fetchone()[0],
                        journal_mode=conn.execute('PRAGMA journal_mode').fetchone()[0],
                        integrity=conn.execute('PRAGMA quick_check').fetchone()[0])
