import csv
import io
import pathlib
import random
import struct
import subprocess
import sys
import tempfile

exe = pathlib.Path(sys.argv[1]).resolve()


def run(*args, ok=True):
    proc = subprocess.run([exe, *map(str, args)], cwd=work, capture_output=True, text=True, timeout=10)
    assert proc.returncode == (0 if ok else 1), (args, proc.stderr, proc.returncode)
    return list(csv.DictReader(io.StringIO(proc.stdout)))


def store(name, rows):
    (work / name).write_text(''.join(' '.join(map(str, row)) + '\n' for row in rows))


with tempfile.TemporaryDirectory() as tmp:
    work = pathlib.Path(tmp)
    rng = random.Random(12)
    base = [[1, 2], [1, 2], [1, 0], [3, 2]] + [[rng.randrange(5, 30), rng.randrange(5, 30)] for _ in range(60)]
    queries = [[1, 1], [17, 8], [4, 5], [20, 28]]
    store('base', base)
    store('q', queries)
    run('build', 'base', 5, 'idx')
    original = (work / 'idx').read_bytes()
    run('build', 'base', 1, 'idx', ok=False)
    assert (work / 'idx').read_bytes() == original
    blocked = work / 'busy.building'
    blocked.mkdir()
    (blocked / 'index').write_bytes(b'unfinished work')
    run('build', 'base', 5, 'busy', ok=False)
    assert not (work / 'busy').exists()
    assert (blocked / 'index').read_bytes() == b'unfinished work'
    writers = [subprocess.Popen([exe, 'build', 'base', str(g), 'shared'], cwd=work,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE) for g in (2, 3, 4, 5)]
    for proc in writers:
        proc.communicate(timeout=10)
    assert sorted(proc.returncode for proc in writers) == [0, 1, 1, 1]
    assert not (work / 'shared.building').exists()
    assert run('search', 'shared', 'q', 3, 0) == run('search', 'idx', 'q', 3, 0)
    for k in (1, 3, 10, len(base)):
        expected = []
        for i, (x, y) in enumerate(queries):
            ranked = sorted(((a-x)**2 + (b-y)**2, j) for j, (a, b) in enumerate(base))
            expected.extend((i, j, d) for d, j in ranked[:k])
        for p in (0, 5):
            rows = run('search', 'idx', 'q', k, p)
            assert [(int(r['query']), int(r['id']), float(r['squared_distance'])) for r in rows] == expected
    # Non-divisible batches and more workers than queries must preserve CSV order.
    for p in (0, 1, 3, 5):
        baseline = run('search', 'idx', 'q', 7, p)
        for threads in (1, 3, 99):
            assert run('search', 'idx', 'q', 7, p, '--threads', threads) == baseline
            if p:
                assert run('search', 'idx', 'q', 7, p, '--packed', '--threads', threads) == baseline
        modes = run('bench-batch', 'idx', 'q', 7, p, 3)
        assert {r['layout'] for r in modes} == ({'original', 'packed'} if p else {'original'})
        assert all(int(r['queries']) == len(queries) and 1 <= int(r['threads']) <= 3 for r in modes)
        assert all(int(r['probes']) == p and int(r['k']) == 7 for r in modes)
    for bad in (('--threads',), ('--threads', 0), ('--threads', -1), ('--threads', 2, '--threads', 4),
                ('--packed', '--packed'), ('--bogus',)):
        run('search', 'idx', 'q', 3, 1, *bad, ok=False)
    run('search', 'idx', 'q', 3, 0, '--packed', ok=False)
    run('bench-batch', 'idx', 'q', 3, 0, 0, ok=False)
    run('bench-batch', 'idx', 'q', 3, 6, 2, ok=False)
    run('search', 'idx', 'q', 65, 1, '--threads', 3, ok=False)

    near = run('search', 'idx', 'q', len(base), 1)
    assert 0 < len(near) < len(base)*len(queries)
    assert len(set((r['query'], r['id']) for r in near)) == len(near)
    report = run('bench', 'idx', 'q', 10)
    assert [int(r['probes']) for r in report] == [0, 1, 2, 4, 5]
    assert float(report[0]['recall_at_k']) == float(report[-1]['recall_at_k']) == 1
    assert float(report[1]['recall_at_k']) < 1
    for row in report:
        hits = run('search', 'idx', 'q', 10, row['probes'])
        counts = []
        for i, (x, y) in enumerate(queries):
            truth = sorted(range(len(base)), key=lambda j: (base[j][0]-x)**2 + (base[j][1]-y)**2)[:10]
            counts.append(sum(int(r['id']) in truth for r in hits if int(r['query']) == i))
        assert int(row['perfect_queries']) == counts.count(10)
        assert int(row['worst_query']) == counts.index(min(counts))
        assert int(row['worst_hits']) == min(counts)
        assert abs(float(row['recall_at_k']) - sum(counts) / (10 * len(queries))) < 1e-6

    for name, rows in [('base.fvecs', base), ('q.fvecs', queries)]:
        (work / name).write_bytes(b''.join(struct.pack('<iff', 2, *r) for r in rows))
    run('build', 'base.fvecs', 5, 'binary')
    for p in (0, 2, 5):
        assert run('search', 'binary', 'q.fvecs', 10, p) == run('search', 'idx', 'q', 10, p)
    valid = struct.pack('<iff', 2, 1, 2)
    for bad in (b'', valid[:-1], valid + b'x', struct.pack('<ii', 0, 1), struct.pack('<ii', -1, 1),
                valid + struct.pack('<iff', 1, 1, 2), struct.pack('<iff', 2, float('inf'), 1)):
        (work / 'bad.fvecs').write_bytes(bad)
        run('build', 'bad.fvecs', 1, 'invalid', ok=False)
        run('search', 'idx', 'bad.fvecs', 1, 0, ok=False)
    # A late malformed query must not leave apparently usable partial results.
    (work / 'bad.fvecs').write_bytes(valid * 3 + struct.pack('<iff', 2, 0, float('nan')))
    for threads in (1, 3):
        assert not run('search', 'idx', 'bad.fvecs', 3, 1, '--threads', threads, ok=False)
    for k, p in [(0, 1), (65, 1), (1, 6), ('3x', 1), (-1, 0)]:
        run('search', 'idx', 'q', k, p, ok=False)
    for text in ('', '1 2\n3\n', 'NaN 1', '1 2x', '\n', '1e99'):
        (work / 'bad').write_text(text)
        run('build', 'bad', 1, 'invalid', ok=False)
    store('bad', [[1, 2, 3]])
    run('search', 'idx', 'bad', 1, 0, ok=False)
    for g in (0, 65):
        run('build', 'base', g, 'invalid', ok=False)
    blob = (work / 'idx').read_bytes()
    for broken in (blob[:10], blob[:-1], blob + b'x', blob[:20]+bytes([blob[20]^1])+blob[21:]):
        (work / 'corrupt').write_bytes(broken)
        run('search', 'corrupt', 'q', 1, 0, ok=False)
    store('same', [[2, 2]]*6)
    run('build', 'same', 4, 'dup')
    assert [int(r['id']) for r in run('search', 'dup', 'same', 3, 1)][:3] == [0, 1, 2]
    # The nearest unfiltered neighbors are all excluded. Filtering after top-k would lose both hits.
    (work / 'allow').write_text('5 3\n3')
    for p in (0, 1, 4):
        filtered = run('search', 'dup', 'same', 3, p, 'allow')
        assert [(int(r['query']), int(r['id'])) for r in filtered] == [(i,j) for i in range(6) for j in (3,5)]
        if p:
            assert run('search', 'dup', 'same', 3, p, '--threads', 4, '--packed', 'allow') == filtered
    (work / 'allow').write_text('')
    assert run('search', 'idx', 'q', 3, 0, 'allow') == []
    assert run('search', 'idx', 'q', 3, 1, 'allow') == []
    assert run('search', 'idx', 'q', 3, 1, 'allow', '--packed', '--threads', 2) == []
    run('search', 'idx', 'q', 3, 0, 'missing', ok=False)
    for text in ('1 64', '0 -1', '4x', '4294967296'):
        (work / 'allow').write_text(text)
        run('search', 'idx', 'q', 3, 0, 'allow', ok=False)
    (work / 'allow').write_text(' '.join(map(str, range(0, len(base), 2))))
    for p in (0, 2, 5):
        all_hits = run('search', 'idx', 'q', len(base), p)
        allowed = [r for r in all_hits if int(r['id']) % 2 == 0]
        expected = [r for i in range(len(queries)) for r in [h for h in allowed if int(h['query']) == i][:3]]
        assert run('search', 'idx', 'q', 3, p, 'allow') == expected
        if p:
            assert run('search', 'idx', 'q', 3, p, 'allow', '--threads', 3, '--packed') == expected

    # One exact tie, one cutoff crossed at dimension 33, one nonzero tail.
    store('scan', [[1] + [0]*64, [-1] + [0]*64, [0]*32 + [2] + [0]*32, [1] + [0]*63 + [1]])
    store('origin', [[0]*65])
    run('build', 'scan', 1, 'work')
    sweep = run('sweep-blocks', 'work', 'origin', 1)
    for round_id in range(1, 6):
        samples = [r for r in sweep if int(r['round']) == round_id]
        assert sorted(int(r['block']) for r in samples) == [0, 1, 2, 4, 8, 16, 32, 64]
        for row in samples:
            b = int(row['block'])
            stop = ((33 + b - 1) // b) * b if b else 65
            assert float(row['mean_dims']) == (3*65 + stop)/4
            assert float(row['mean_checks']) == ((3*(65//b) + stop//b)/4 if b else 0)
    run('sweep-blocks', 'work', 'origin', 5, ok=False)
    run('sweep-blocks', 'work', 'q', 1, ok=False)

    # Partial sums can tie the current cutoff before a nonzero last coordinate.
    for dim in (1, 2, 3, 7, 8, 9, 15, 16, 17, 32, 33, 63, 64, 65, 128, 129):
        points = [[1] + [0]*(dim-1), [-1] + [0]*(dim-1), [50]*dim,
                  [0]*(dim-1) + [0.5], [0]*(dim-1) + [0.25]]
        if dim > 1:
            points.append([1] + [0]*(dim-2) + [2])
        points += [[rng.randint(-8, 8)/4 for _ in range(dim)] for _ in range(24)]
        query_rows = [[0]*dim, [0.25]*dim, points[-1]]
        store('points', points)
        store('probe', query_rows)
        target = f'blocks-{dim}'
        run('build', 'points', 4, target)
        expected = []
        for i, q in enumerate(query_rows):
            ranked = sorted((sum((a-b)**2 for a,b in zip(point,q)), j) for j,point in enumerate(points))
            expected.extend((i, j, distance) for distance,j in ranked[:4])
        sweep = run('sweep-blocks', target, 'probe', 4)
        assert all(0 < float(r['mean_dims']) <= dim for r in sweep)
        comparison = run('compare-pruning', target, 'probe', 4)
        assert [(int(r['round']), int(r['prune']), int(r['queries'])) for r in comparison] == [
            (i + 1, mode, len(query_rows)) for i in range(5) for mode in (i % 2, 1 - i % 2)]
        for probes in (0, 4):
            result = run('search', target, 'probe', 4, probes)
            assert [(int(r['query']), int(r['id']), float(r['squared_distance'])) for r in result] == expected
