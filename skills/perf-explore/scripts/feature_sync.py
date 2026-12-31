"""Publish a completed KMHv3 exploration to the optional xs-history-context/v2 catalog."""
from contextlib import closing
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

from xs_paper_flow import baseline_context as context, feature_db, feature_web, history_kb as kb


SUITES = {'SPEC2006': 'overall_avg', 'SPECint2006': 'int_avg', 'SPECfp2006': 'fp_avg'}
CONFIG = 'kmhv3-native-full'


def read_gate(path, dataset):
    metadata = dict(line.split(': ', 1) for line in (path.parent / 'metadata.txt').read_text().splitlines()
                    if ': ' in line)
    if metadata['config_name'] != 'kmhv3' or metadata['benchmark_type'] != dataset:
        raise ValueError(f'Expected single-core KMHv3 on {dataset}: {path}')
    gate = json.loads(path.read_text())
    if (gate['status'] != 'verified' or gate['scorable'] != 145 or gate['correct'] != 145
            or not gate['profile'] or not gate['ref'] or gate['commit'] != metadata['commit']):
        raise ValueError(f'Incomplete 0.3cov gate: {path}')
    scores = gate['official']
    if not all(kb.positive(scores[b]) for b in kb.BENCHMARKS):
        raise ValueError(f'Invalid benchmark score: {path}')
    metrics = [dict(name=b, benchmark=b, level='benchmark', metric='score', formula='gem5-official-0.3cov',
                    value=scores[b], status='valid', coverage_weight=None, valid_members=None,
                    total_members=None, source_uri=str(path)) for b in kb.BENCHMARKS]
    kb._summaries(metrics, 'gem5-official-0.3cov')
    for m in metrics:
        if m['level'] == 'suite':
            score = scores[SUITES[m['name']]]
            if not math.isclose(score, m['value']):
                raise ValueError(f'Inconsistent suite score: {path}')
            m.update(value=score, source_uri=str(path))
    return gate, metrics


def collect(store, run_id, selection):
    with store.connect(readonly=True) as ledger:
        run = ledger.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
        if not run or run['status'] != 'completed':
            raise ValueError(f'Expected a completed run: {run_id}')
        rows = {i['id']: i for i in ledger.execute('SELECT * FROM iterations WHERE run_id=?', (run_id,))}
    if selection is None:
        selection = json.loads(run['provenance_json']).get('features')
    if not selection or 'clean' in selection:
        raise ValueError('Select measured variants in provenance.features and reserve clean for the baseline')
    dataset = json.loads(run['metrics_json'])['scope']
    if not dataset.startswith('spec06-') or not dataset.endswith('-0.3c'):
        raise ValueError('Expected a SPEC06 0.3cov dataset')
    arms = {}
    for name, spec in selection.items():
        i = rows[spec['iteration']]
        evidence = json.loads(i['evidence_json'])
        metrics = json.loads(i['metrics_json'])
        identity = metrics['identity']
        if (i['status'] not in ('completed', 'promising', 'rejected') or metrics['verified'] != 145
                or not spec['subsystems'] or not set(spec['subsystems']) <= set(kb.SUBSYSTEMS)):
            raise ValueError(f'Invalid measurement or subsystem: {name}')
        baseline = Path(evidence['baseline']) / 'gate.json'
        if not arms:
            clean, values = read_gate(baseline, dataset)
            checkpoints = (baseline.parent / 'checkpoints.lst').read_text().splitlines()
            if clean['ini'] or len({line.split()[0] for line in checkpoints}) != 145:
                raise ValueError(f'Expected an unmodified 145-point baseline: {baseline}')
            conditions = (identity['seed'], identity['window'])
            arms['clean'] = (baseline, clean, values)
        path = Path(evidence['integrity'])
        gate, values = read_gate(path, dataset)
        if (baseline != arms['clean'][0] or clean['commit'] != identity['baseline']
                or (path.parent / 'checkpoints.lst').read_text().splitlines() != checkpoints
                or gate['commit'] != identity['candidate'] or gate['ci_run'] != evidence['ci_run']
                or (identity['seed'], identity['window']) != conditions
                or any(gate[k] != clean[k] for k in ('profile', 'ref'))):
            raise ValueError(f'Mismatched baseline, identity or CI evidence: {name}')
        if any(gate['official'] == other['official'] for _, other, _ in arms.values()):
            raise ValueError(f'Exclude equivalent controls and repeats: {name}')
        arms[name] = (path, gate, values)
    return run, dataset, selection, conditions, arms


def add_feature(db, run_id, name, spec, dataset, group, date, arms):
    base, target = f'perf-explore:{run_id}:clean', f'perf-explore:{run_id}:{name}'
    fid, tid = kb.ident(['experiment', target]), kb.ident([base, target])
    baseline, clean, left = arms['clean']
    path, gate, right = arms[name]
    # Configuration comparisons must not enter the clean single-commit population.
    modules = spec['subsystems']
    common = dict(platform='GEM5', target_commit=gate['commit'], date=date,
                  title=f"{name} · {spec['title']}", primary_subsystem=modules[0],
                  subsystems_json=kb.dumps(modules), paths_json=kb.dumps(spec.get('paths', [])),
                  granularity='mixed_interval', scope_kind='measured_profile', subset_only=0)
    pairs = kb.paired_metrics(left, right)
    deltas = {p['name']: p['delta_pct'] for p in pairs if p['level'] == 'suite'}
    ranked = sorted((p for p in pairs if p['level'] == 'benchmark'), key=lambda p: p['delta_pct'])
    evidence = dict(base_source=str(baseline), target_source=str(path), paired_benchmark_count=len(ranked),
                    measured_points=145, baseline_ci=clean['ci_run'], ci_run=gate['ci_run'], **spec)
    transition = dict(common, transition_id=tid, config=CONFIG, group_key=group, base_run_id=base,
                      target_run_id=target, base_commit=clean['commit'], change_kind='mechanism_impl',
                      comparability_status='same_profile_history', relation='controlled_experiment',
                      commit_count=spec.get('commit_count'), commits_json='[]', label_source='perf-explore',
                      delta_spec06_pct=deltas['SPEC2006'], delta_specint_pct=deltas['SPECint2006'],
                      delta_specfp_pct=deltas['SPECfp2006'], evidence_json=kb.dumps(evidence),
                      top_positive_json=kb.dumps([p for p in reversed(ranked) if p['delta_pct'] > 0][:5]),
                      top_negative_json=kb.dumps([p for p in ranked if p['delta_pct'] < 0][:5]))
    kb._insert(db, 'feature_transitions', transition)
    for pair in pairs:
        kb._insert(db, 'transition_workloads', dict(transition_id=tid, **pair))
    result = feature_db._result(transition, pairs, dataset)
    result['variant'] = name
    scores = gate['official']
    mode = f"CI {gate['ci_run']}" if gate['ci_run'] else '本地非 CI'
    description = (f"perf-explore {run_id} · {mode} · 0.3cov 145/145 · score/GHz\n"
                   f"INT {clean['official']['int_avg']:.6f} → {scores['int_avg']:.6f}，"
                   f"FP {scores['fp_avg']:.6f}，SPEC06 {scores['overall_avg']:.6f}。")
    kb._insert(db, 'feature_catalog', dict(common, feature_id=fid, source='experiment', description=description,
               feature_keys_json=kb.dumps([target]), results_json=kb.dumps([result]), analysis_json=kb.dumps([evidence])))
    kb._insert(db, 'feature_evidence', dict(feature_id=fid, transition_id=tid, granularity=common['granularity']))
    return fid, tid


def insert_run(db, run, dataset, selection, conditions, arms):
    meta = dict(db.execute('SELECT key,value FROM kb_meta'))
    if meta.get('context_schema_version') != context.CONTEXT_VERSION:
        raise ValueError('Expected an xs-history-context/v2 Feature database')
    key = 'perf-explore:' + run['id']
    source = kb.ident(key)
    stamp = run['updated_at']
    group = kb.ident([key, dataset, conditions])
    coverage = kb.dumps(dict(dataset=dataset, points=145, variants=sorted(selection),
        fingerprint=kb.ident([selection, conditions, dataset, run['artifact_path'],
                              {n: [str(p), g] for n, (p, g, _) in arms.items()}])))
    previous = db.execute('SELECT coverage_json FROM data_sources WHERE source_id=?', (source,)).fetchone()
    if previous:
        if previous[0] != coverage:
            raise ValueError(f'Conflicting evidence for an archived run: {key}')
        return 'unchanged'
    kb._insert(db, 'data_sources', dict(source_id=source, source_path=run['artifact_path'], snapshot_at=stamp,
               record_count=len(arms), coverage_json=coverage, notes=key))
    for name, (path, gate, values) in arms.items():
        rid = f'{key}:{name}'
        metadata = {k: gate[k] for k in ('ref', 'profile', 'ci_run', 'ini')}
        metadata.update(seed=conditions[0], window=conditions[1], run_id=run['id'])
        kb._insert(db, 'history_runs', dict(run_id=rid, source_id=source, platform='GEM5', config=CONFIG,
                   group_key=group, dataset=dataset, commit_sha=gate['commit'], date=stamp[:10], observed_at=stamp,
                   title=f"{run['title']} / {name}", scope_kind='paper_experiment', subset_only=0,
                   conditions_status='verified', source_uri=str(path), metadata_json=kb.dumps(metadata)))
        for value in values:
            kb._insert(db, 'workload_history', dict(run_id=rid, **value))
    ids = dict(add_feature(db, run['id'], name, spec, dataset, group, stamp[:10], arms)
               for name, spec in selection.items())
    # Materialize only the new observations. A full rebuild would replace curated mappings.
    concepts, mapping = context.concepts_for(v for v in feature_db.load(db) if v['feature_id'] in ids)
    for row in concepts.values():
        for field in ('subsystems', 'target_bottlenecks'):
            row[field + '_json'] = kb.dumps(row.pop(field))
        kb._insert(db, 'feature_concepts', row)
    for row in mapping.values():
        kb._insert(db, 'feature_concept_map', row)
    engine = context.ContextEngine(db)
    for tid in ids.values():
        row = engine.observations[tid]
        for field in ('counter_evidence', 'baseline_context'):
            row[field + '_json'] = kb.dumps(row.pop(field))
        kb._insert(db, 'observation_diagnostics', row)
    return 'inserted'


def sync(store, run_id, selection=None):
    path = Path(os.environ['PERF_EXPLORE_FEATURE_DB']).expanduser().resolve()
    batch = collect(store, run_id, selection)
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        db.execute('BEGIN IMMEDIATE')
        status = insert_run(db, *batch)
    # Always retry publication, including when the database transaction already succeeded.
    result = dict(run=run_id, database=str(path), status=status, variants=sorted(batch[2]))
    sites = [os.getenv(k) for k in ('PERF_EXPLORE_FEATURE_SITE', 'PERF_EXPLORE_FEATURE_MIRROR') if os.getenv(k)]
    if sites:
        with tempfile.TemporaryDirectory(dir=os.getenv('TMPDIR', Path.home() / '.tmp')) as stage:
            result['export'] = feature_web.export_site(path, stage)
            for site in sites:
                copy = subprocess.run(['rsync', '-rc', '--delay-updates', '--', stage + '/', site],
                                      capture_output=True, text=True)
                if copy.returncode:
                    raise ValueError(f'Database {status}, failed to publish {site}: {copy.stderr.strip()}')
        result['sites'] = sites
    return result
