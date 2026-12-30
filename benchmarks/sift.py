"""Compare single-query searches on the ANN-Benchmarks SIFT corpus, offline."""
import argparse
import csv
import io
from pathlib import Path
import subprocess
import struct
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
    times, answers = [], []
    for repeat in range(5):
        for row in queries:
            q = row[None]
            start = perf_counter_ns()
            distances, ids = index.search(q, K)
            times.append((perf_counter_ns() - start) / 1000)
            if not repeat:
                answers.append((distances[0], ids[0]))
    return answers, np.mean(times), np.percentile(times, 95, method='inverted_cdf')


def read_vlb1(path, rows, dim, groups):
    # Index is freshly built by this process; skip the (potentially 512 MB) base matrix.
    with path.open('rb') as f:
        if struct.unpack('<4I', f.read(16)) != (0x31424C56, dim, rows, groups):
            raise ValueError('unexpected VLB1 header')
        f.seek(16 + rows * dim * 4)
        centers = np.fromfile(f, '<f4', groups * dim).reshape(groups, dim)
        labels = np.fromfile(f, '<u4', rows).astype(np.int64)
    if len(labels) != rows or labels.max() >= groups:
        raise ValueError('invalid group assignments')
    return centers, labels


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
    modes.add_argument('--sweep-blocks', action='store_true', help='compare plain Flat with 1..64 dimensional blocks')
    modes.add_argument('--batch', type=int, nargs=2, metavar=('PROBES', 'THREADS'),
                       help='time ordered batches, including worker startup and joining, without Faiss')
    args = parser.parse_args()
    if args.batch and (not 0 <= args.batch[0] <= args.groups or args.batch[1] <= 0):
        parser.error('batch requires 0..groups probes and positive threads')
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
        if args.batch:
            raw = run('bench-batch', 'idx', 'q.fvecs', K, *args.batch)
            print(raw, end='')
            rows = list(csv.DictReader(io.StringIO(raw)))
            print('layout,threads,pack_ms,median_batch_ms,median_qps')
            for layout, threads in sorted({(r['layout'], int(r['threads'])) for r in rows}):
                group = [r for r in rows if r['layout'] == layout and int(r['threads']) == threads]
                ms = np.median([float(r['batch_ms']) for r in group])
                print(f"{layout},{threads},{float(group[0]['pack_ms']):.3f},{ms:.3f},{1000 * len(queries) / ms:.1f}")
            return
        if args.sweep_blocks:
            raw = run('sweep-blocks', 'idx', 'q.fvecs', K)
            print(raw, end='')
            results = list(csv.DictReader(io.StringIO(raw)))
            print('Flat results identical; per-candidate work and median query time')
            print('block,mean_dims,mean_checks,median_us')
            for block in sorted({int(r['block']) for r in results}):
                rows = [r for r in results if int(r['block']) == block]
                elapsed = np.median([float(r['mean_us']) for r in rows])
                print(f"{block},{float(rows[0]['mean_dims']):.2f},{float(rows[0]['mean_checks']):.2f},{elapsed:.2f}")
            return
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

        # Reuse VectorLab's persisted centroids and assignments; only query-time
        # work is timed, with one Faiss/OpenMP thread and one query per call.
        centers, labels = read_vlb1(Path(tmp) / 'idx', len(base), base.shape[1], args.groups)
        quantizer = faiss.IndexFlatL2(base.shape[1])
        quantizer.add(centers)
        ivf = faiss.IndexIVFFlat(quantizer, base.shape[1], args.groups, faiss.METRIC_L2)
        ivf.is_trained = True
        # Pass the exact assignments, not a float32 approximation to C++ training.
        build_start = perf_counter_ns()
        ivf.add_core(len(base), faiss.swig_ptr(base), None, faiss.swig_ptr(labels))
        add_ms = (perf_counter_ns() - build_start) / 1e6
        sizes = np.bincount(labels, minlength=args.groups)
        if ivf.ntotal != len(base) or any(ivf.invlists.list_size(g) != n for g, n in enumerate(sizes)):
            raise ValueError('Faiss IVF did not retain the supplied assignments')
        # Match the C++ left-to-right double accumulation and break ties by group ID.
        d2 = np.zeros((len(queries), args.groups), dtype=np.float64)
        for j in range(base.shape[1]):
            delta = queries[:, j, None].astype(np.float64) - centers[:, j]
            d2 += delta * delta
        order = np.argsort(d2, axis=1, kind='stable')
        print(f'Faiss IVF: VectorLab groups; add_ms={add_ms:.2f}; single-query search includes center selection')
        print('probes,mean_candidates,recall_at_k,perfect_queries,mean_us,p95_us,tied_id_sets')
        probes = 1
        while True:
            ivf.nprobe = probes
            found, ivf_mean, ivf_p95 = measure(ivf, queries)
            expected = [[] for _ in queries]
            for row in csv.DictReader(io.StringIO(run('search', 'idx', 'q.fvecs', K, probes))):
                expected[int(row['query'])].append((float(row['squared_distance']), int(row['id'])))
            matches = perfect = candidates = tied = 0
            for i, (dist, ids) in enumerate(found):
                selected_groups = order[i, :probes]
                actual_groups = quantizer.search(queries[i:i+1], probes)[1][0]
                if set(actual_groups) != set(selected_groups):
                    raise ValueError(f'coarse-group mismatch at query {i}, probes={probes}')
                count = int(sizes[selected_groups].sum())
                candidates += count
                valid = ids >= 0  # Faiss pads short lists with -1
                ids = ids[valid]
                if (len(ids) != min(count, K) or len(set(ids)) != len(ids) or np.any(ids >= len(base))
                        or not np.isin(labels[ids], selected_groups).all()):
                    raise ValueError(f'invalid Faiss IVF result at query {i}, probes={probes}')
                actual = np.sum((base[ids].astype(np.float64) - queries[i]) ** 2, axis=1)
                np.testing.assert_array_equal(actual, dist[valid])
                np.testing.assert_array_equal(actual, [d for d, _ in expected[i]])
                tied += set(ids) != {j for _, j in expected[i]}
                hits = len(truth[i].intersection(ids))
                matches += hits
                perfect += hits == K
            print(f'{probes},{candidates / len(queries):.2f},{matches / (K * len(queries)):.6f},'
                  f'{perfect},{ivf_mean:.2f},{ivf_p95:.2f},{tied}')
            if probes == args.groups:
                break
            probes = min(args.groups, 2 * probes)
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
