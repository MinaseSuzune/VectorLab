"""Compare single-query searches on the ANN-Benchmarks SIFT corpus, offline."""
import argparse
import csv
import io
from pathlib import Path
import subprocess
import tempfile
from time import perf_counter_ns

import h5py
import numpy as np


K = 10


def write_vectors(path, values):
    # Prefix each block's rows without duplicating the entire corpus in memory.
    with path.open('wb') as out:
        for offset in range(0, len(values), 8192):
            block = values[offset:offset + 8192]
            rows = np.empty((len(block), block.shape[1] + 1), dtype='<f4')
            rows.view('<i4')[:, 0] = block.shape[1]
            rows[:, 1:] = block
            rows.tofile(out)


def measure(index, queries):
    for row in queries[:10]:
        index.search(row[None], K)
    times = []
    answers = []
    for repeat in range(5):
        for row in queries:
            start = perf_counter_ns()
            distances, ids = index.search(row[None], K)
            times.append((perf_counter_ns() - start) / 1000)
            if not repeat:
                answers.append((distances[0], ids[0]))
    return answers, np.mean(times), np.percentile(times, 95, method='inverted_cdf')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('corpus', type=Path)
    parser.add_argument('--rows', type=int, default=10000)
    parser.add_argument('--queries', type=int, default=100)
    parser.add_argument('--offset', type=int, default=0, help='first test row, zero-based')
    parser.add_argument('--groups', type=int, default=32)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--hnsw', action='store_true', help='also build a Faiss HNSW graph (extra time and RAM)')
    modes.add_argument('--compare-pruning', action='store_true', help='paired Flat timings without Faiss')
    args = parser.parse_args()
    if not K <= args.rows <= 1000000 or not 1 <= args.groups <= args.rows:
        parser.error('rows 10..1000000, groups 1..rows')
    if args.offset < 0 or not 1 <= args.queries <= 10000 - args.offset:
        parser.error('select a nonempty query range within [0, 10000)')
    selected = slice(args.offset, args.offset + args.queries)
    with h5py.File(args.corpus, 'r') as data:
        if (data.attrs['distance'] != 'euclidean' or data['train'].shape != (1000000, 128)
                or data['test'].shape != (10000, 128)):
            raise ValueError('expected ANN-Benchmarks sift-128-euclidean')
        base = data['train'][:args.rows]
        queries = data['test'][selected]
        # The published neighbors are invalid when the base is truncated.
        published = data['distances'][selected, :K] if len(base) == 1000000 else None
    print(f'rows={len(base)} queries={len(queries)} offset={args.offset} groups={args.groups} k={K}', flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        def run(*cmd):
            return subprocess.check_output([args.exe.resolve(), *map(str, cmd)], cwd=tmp, text=True)

        write_vectors(Path(tmp) / 'base.fvecs', base)
        write_vectors(Path(tmp) / 'q.fvecs', queries)
        print(run('build', 'base.fvecs', args.groups, 'idx'), end='')
        if args.compare_pruning:
            raw = run('compare-pruning', 'idx', 'q.fvecs', K)
            print(raw, end='')
            pairs = list(csv.DictReader(io.StringIO(raw)))
            off, on = [np.median([float(r['mean_us']) for r in pairs if r['prune'] == mode])
                       for mode in ('0', '1')]
            print(f'Flat results identical; median_us off={off:.2f} on={on:.2f}')
            if off > 0:
                print(f'time reduction={(1 - on / off) * 100:.2f}%')
            return
        import faiss
        faiss.omp_set_num_threads(1)
        print(f'faiss={faiss.__version__}')
        raw = run('search', 'idx', 'q.fvecs', K, 0)
        rows = list(csv.DictReader(io.StringIO(raw)))
        if len(rows) != len(queries) * K:
            raise ValueError('incomplete Flat result')
        reference = faiss.IndexFlatL2(128)
        reference.add(base)
        exact, mean, p95 = measure(reference, queries)
        del reference
        truth = []
        for i, (distances, _) in enumerate(exact):
            hits = rows[i*K:(i+1)*K]
            ids = [int(hit['id']) for hit in hits]
            if (any(int(hit['query']) != i for hit in hits) or len(set(ids)) != K
                    or min(ids) < 0 or max(ids) >= len(base)):
                raise ValueError(f'invalid Flat IDs at query {i}')
            # Equal distances may have different legal IDs at rank K.
            actual = np.sum((base[ids].astype(np.float64) - queries[i]) ** 2, axis=1)
            np.testing.assert_array_equal(actual, [float(h['squared_distance']) for h in hits])
            np.testing.assert_array_equal(actual, distances)
            if published is not None:
                np.testing.assert_allclose(np.sqrt(actual), published[i], rtol=1e-6)
            truth.append(set(ids))
        print(f'Flat distances verified: {len(rows)} against Faiss' + (' and published truth' if published is not None else ''))
        print(f'Faiss Flat mean_us={mean:.2f} p95_us={p95:.2f}')
        print(run('bench', 'idx', 'q.fvecs', K), end='', flush=True)
    if args.hnsw:
        graph = faiss.IndexHNSWFlat(128, 16)
        graph.hnsw.efConstruction = 80
        start = perf_counter_ns()
        graph.add(base)
        print(f'Faiss HNSW M=16 efConstruction=80 build_ms={(perf_counter_ns()-start)/1e6:.2f}')
        for ef in (16, 64, 128):
            graph.hnsw.efSearch = ef
            found, mean, p95 = measure(graph, queries)
            counts = [len(expected.intersection(ids)) for expected, (_, ids) in zip(truth, found)]
            print(f'efSearch={ef} recall={sum(counts)/(K*len(counts)):.6f} perfect={counts.count(K)} '
                  f'worst_hits={min(counts)} mean_us={mean:.2f} p95_us={p95:.2f}')


if __name__ == '__main__':
    main()
