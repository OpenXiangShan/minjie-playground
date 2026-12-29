#!/usr/bin/env python3
"""Record papers and experiments in the shared exploration ledger."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import signal
import sqlite3
import sys
import tempfile
import uuid

if __name__ == '__main__':
    sys.dont_write_bytecode = True

from store import STATUSES, TABLES, Store, encode, shared_dir


UPDATE_FIELDS = """Writable --data fields by table (decode and merge *_json from show before replacing an object)
  papers: title, local_path, insight, subsystem, survey_status, metadata
  runs: paper_id, parent_id, title, goal, bottleneck, hypothesis, status,
        root_cause, lessons, worktree, artifact_path, log_path, metrics, provenance
  iterations: parent_id, variant, hypothesis, expected_observation, bottleneck,
              status, root_cause, lessons, worktree, artifact_path, log_path,
              metrics, evidence
Use provenance for runs and evidence for iterations."""


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def copy_paper(source, home):
    """Publish a verified, content-addressed paper without replacing existing files."""
    before = source.stat()
    directory = shared_dir(home / 'papers')
    with tempfile.NamedTemporaryFile(dir=directory, prefix='.paper-') as scratch:
        with source.open('rb') as stream:
            shutil.copyfileobj(stream, scratch)
        scratch.flush()
        os.fsync(scratch.fileno())
        digest = sha256(scratch.name)
        after = source.stat()
        if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino) or sha256(source) != digest:
            raise ValueError('Paper changed while copying; retry')
        target = directory / (digest + source.suffix.lower())
        os.chmod(scratch.name, 0o660)
        try:
            os.link(scratch.name, target)
        except FileExistsError:
            pass
        if sha256(target) != digest:
            raise ValueError(f'Paper checksum mismatch: {target}')
    return target, digest


def include_archives(home, result):
    """Attach exact source matches from local archive indexes without touching the ledger."""
    sources = {}
    for table in ('runs', 'iterations'):
        for row in result[table]:
            for key in ('log_path', 'artifact_path'):
                if row.get(key):
                    sources.setdefault(row[key], []).append(row)
    if not sources:
        return
    for index in (home / 'references').glob('board-*/sources.tsv'):
        try:
            with index.open(encoding='utf-8-sig') as stream:
                for line in stream:
                    fields = line.rstrip('\n').split('\t')
                    if len(fields) != 5 or fields[2] not in sources:
                        continue
                    archive, _, source, _, _ = fields
                    for row in sources[source]:
                        if archive != source and archive not in row.setdefault('archive_paths', []):
                            row['archive_paths'].append(archive)
        except (OSError, UnicodeError):
            continue


def payload(text):
    if not text:
        return {}
    value = json.loads(Path(text[1:]).expanduser().read_text() if text.startswith('@') else text)
    if not isinstance(value, dict):
        raise ValueError('--data must be a JSON object')
    # Natural field names also work in --data.
    for field in ('metrics', 'evidence', 'metadata', 'provenance'):
        if field in value:
            value[field + '_json'] = value.pop(field)
    return value


def parser():
    p = argparse.ArgumentParser(
        prog='skills/perf-explore/scripts/cli.py',
        description='Shared ledger for papers and runs (default /nfs/home/share/perf-explore)')
    p.add_argument('--home', help='Override PERF_EXPLORE_HOME')
    p.add_argument('--db', help='Override PERF_EXPLORE_DB')
    sub = p.add_subparsers(dest='command', required=True)
    sub.add_parser('init')
    sub.add_parser('stats')
    paper = sub.add_parser('paper', help='Record or update a paper and its key insight. Copy local PDFs to the shared library.')
    paper.add_argument('--id')
    paper.add_argument('--title', required=True)
    paper.add_argument('--path')
    paper.add_argument('--insight')
    paper.add_argument('--subsystem')
    paper.add_argument('--survey-status')
    paper.add_argument('--data')
    start = sub.add_parser('start', help='Register a run immediately and generate ai_task.md')
    start.add_argument('--id')
    start.add_argument('--title', required=True)
    start.add_argument('--goal', required=True)
    start.add_argument('--paper-id')
    start.add_argument('--parent')
    start.add_argument('--worktree')
    start.add_argument('--bottleneck')
    start.add_argument('--hypothesis')
    start.add_argument('--data')
    iteration = sub.add_parser('iterate', help='Record a falsifiable experiment. Use a fresh ID and specify the parent for each new variant.')
    iteration.add_argument('--id')
    iteration.add_argument('--run', required=True)
    iteration.add_argument('--parent')
    iteration.add_argument('--variant', required=True)
    iteration.add_argument('--hypothesis', required=True)
    iteration.add_argument('--expect', required=True)
    iteration.add_argument('--status', choices=STATUSES)
    iteration.add_argument('--data')
    update = sub.add_parser('update', help='Update selected fields and save a full snapshot for each change',
                            description=UPDATE_FIELDS, formatter_class=argparse.RawDescriptionHelpFormatter)
    update.add_argument('kind', choices=('paper', 'run', 'iteration'))
    update.add_argument('id')
    update.add_argument('--data', required=True)
    listing = sub.add_parser('list')
    listing.add_argument('table', choices=TABLES)
    listing.add_argument('--limit', type=int, default=100)
    listing.add_argument('--offset', type=int, default=0)
    listing.add_argument('--run')
    listing.add_argument('--status')
    listing.add_argument('--subsystem')
    query = sub.add_parser('query', help='Search papers, hypotheses, lessons, metrics and paths to original evidence')
    query.add_argument('query')
    query.add_argument('--limit', type=int, default=50)
    query.add_argument('--offset', type=int, default=0)
    show = sub.add_parser('show')
    show.add_argument('table', choices=TABLES)
    show.add_argument('id')
    return p


def main(argv=None):
    signal.signal(signal.SIGTERM, lambda number, _: sys.exit(128 + number))
    args = parser().parse_args(argv)
    store = Store(args.home, args.db)
    try:
        if args.command == 'init':
            with store.connect():
                pass
            result = store.stats()
        elif args.command == 'stats':
            result = store.stats()
        elif args.command == 'paper':
            values = payload(args.data)
            values.update(title=args.title)
            for field in ('id', 'insight', 'subsystem', 'survey_status'):
                if getattr(args, field) is not None:
                    values[field] = getattr(args, field)
            if args.path:
                source = Path(args.path).expanduser().resolve()
                with store.connect() as conn:
                    destination, digest = copy_paper(source, store.home)
                    values['local_path'] = str(destination)
                    if 'id' not in values:
                        known = conn.execute('SELECT id FROM papers WHERE local_path=?', (str(destination),)).fetchone()
                        values['id'] = known[0] if known else 'paper-' + digest[:24]
                    old = conn.execute('SELECT metadata_json FROM papers WHERE id=?', (values['id'],)).fetchone()
                    metadata = json.loads(old[0]) if old else {}
                    extra = values.get('metadata_json', {})
                    if isinstance(extra, str):
                        extra = json.loads(extra)
                    if not isinstance(extra, dict):
                        raise ValueError('Expected a metadata object')
                    paths = set()
                    if metadata.get('sha256', digest) == digest:
                        paths.update(metadata.get('source_paths', []))
                        if metadata.get('source_path'):
                            paths.add(metadata['source_path'])
                    paths.add(str(source))
                    values['metadata_json'] = {**metadata, **extra, 'sha256': digest,
                                               'source_path': str(source), 'source_paths': sorted(paths)}
                    result = store.put('papers', values, conn=conn)
            else:
                result = store.put('papers', values)
        elif args.command == 'start':
            values = payload(args.data)
            rid = args.id or uuid.uuid4().hex
            if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}', rid):
                raise ValueError('Run id must be 1..100 letters, digits, dot, underscore or hyphen')
            values.update(id=rid, title=args.title, goal=args.goal)
            for field, arg in (('paper_id', args.paper_id), ('parent_id', args.parent), ('worktree', args.worktree),
                               ('bottleneck', args.bottleneck), ('hypothesis', args.hypothesis)):
                if arg is not None:
                    values[field] = arg
            directory = shared_dir(store.home / 'runs' / rid)
            values.setdefault('artifact_path', str(directory))
            result = store.put('runs', values)
            task = directory / 'ai_task.md'
            entry = Path(__file__).resolve()
            prompt = entry.parents[1] / 'references' / 'workflow.md'
            command = shlex.join([str(entry), '--home', str(store.home), '--db', str(store.path)])
            context = {k: result[k] for k in ('id', 'paper_id', 'parent_id', 'goal', 'bottleneck', 'hypothesis', 'worktree', 'artifact_path')}
            paper_command = f"ledger show papers {shlex.quote(result['paper_id'])}\n" if result['paper_id'] else ''
            content = (f'# {args.title}\n\nContinue updating the registered run `{rid}`. Do not call `start` again.\n\n'
                       f'The ledger is stored at `{store.path}`.\n\n## Task context\n\n```json\n{encode(context)}\n```\n\n'
                       'Check host, ledger mount and worktree visibility first. Run this Bash block to use `ledger` with the registered home and database.\n\n```bash\n'
                       f'ledger() {{ {command} "$@"; }}\n'
                       f'ledger show runs {shlex.quote(rid)}\n{paper_command}```\n\n')
            # The saved task lives outside the skill. Keep local reference links usable.
            content += re.sub(r'\]\(([\w./-]+\.md)\)',
                              lambda m: f']({(prompt.parent / m[1]).resolve().as_uri()})', prompt.read_text())
            if not task.exists():
                task.write_text(content)
                task.chmod(0o660)
            result['task'] = str(task)
        elif args.command == 'iterate':
            values = payload(args.data)
            values.update(id=args.id or uuid.uuid4().hex, run_id=args.run, variant=args.variant,
                          hypothesis=args.hypothesis, expected_observation=args.expect)
            if args.status is not None:
                values['status'] = args.status
            values.setdefault('status', 'running')
            if args.parent:
                values['parent_id'] = args.parent
            result = store.put('iterations', values)
        elif args.command == 'update':
            table = dict(paper='papers', run='runs', iteration='iterations')[args.kind]
            record = store.show(table, args.id)
            values = payload(args.data)
            invalid = values.keys() - (record.keys() - {'id', 'run_id', 'created_at', 'updated_at'})
            if invalid:
                raise ValueError(f'Invalid update fields for {table}: {sorted(invalid)}\n{UPDATE_FIELDS}')
            values['id'] = args.id
            result = store.put(table, values)
        elif args.command == 'list':
            result = store.list(args.table, args.limit, args.offset, args.run, args.status, args.subsystem)
        elif args.command == 'query':
            result = store.search(args.query, args.limit, args.offset)
            include_archives(store.home, result)
            if not args.offset and not any(result.values()) and (len(args.query.split()) > 1 or len(args.query) >= 12):
                hint = 'No exact substring match. Try separate short keywords. Resume with show runs <id> or show papers <id>.'
                print(encode(dict(hint=hint)), file=sys.stderr)
        elif args.command == 'show':
            result = store.show(args.table, args.id)
        print(encode(result))
        return 0
    except (ValueError, OSError, TimeoutError, sqlite3.Error) as e:
        print(encode(dict(error=str(e))), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
