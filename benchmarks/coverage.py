"""Audit IVF candidate coverage on all SIFT1M queries without repeating a full scan."""
import argparse
import csv
import io
from pathlib import Path
import subprocess
import tempfile

import h5py
import numpy as np

from sift import K, write_vectors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    parser.add_argument('corpus', type=Path)
    args = parser.parse_args()
    exe = args.exe.resolve()
    with h5py.File(args.corpus, 'r') as data, tempfile.TemporaryDirectory() as tmp:
        base = data['train']
        if (base.shape != (1000000, 128) or data['test'].shape != (10000, 128)
                or data.attrs['distance'] != 'euclidean'):
            raise ValueError('expected original ANN-Benchmarks SIFT1M splits')
        queries = data['test'][:]
        ids = data['neighbors'][:, :K]
        distances = data['distances'][:, :K+1]
        if (ids.min() < 0 or ids.max() >= len(base) or np.any(np.diff(np.sort(ids), axis=1) == 0)
                or not np.isfinite(distances).all() or np.any(np.diff(distances, axis=1) < 0)):
            raise ValueError('invalid published neighbor table')
        root = Path(tmp)
        write_vectors(root / 'base.fvecs', base)
        subprocess.run([exe, 'build', 'base.fvecs', '32', 'idx'], cwd=root, check=True)
        # Read only centers and assignments from the freshly built local VLB1.
        with (root / 'idx').open('rb') as f:
            header = np.fromfile(f, dtype='<u4', count=4)
            if header.tolist() != [0x31424C56, 128, len(base), 32]:
                raise ValueError('unexpected index format')
            f.seek(16 + len(base) * 128 * 4)
            centers = np.fromfile(f, dtype='<f4', count=32*128).reshape(32, 128)
            labels = np.fromfile(f, dtype='<u4', count=len(base))
        # Keep the same left-to-right double accumulation and ID tie-break as C++.
        d2 = np.zeros((len(queries), len(centers)), dtype=np.float64)
        for j in range(queries.shape[1]):
            delta = queries[:, j, None].astype(np.float64) - centers[:, j]
            d2 += delta * delta
        order = np.argsort(d2, axis=1, kind='stable')
        ranks = np.argsort(order, axis=1) + 1
        needed = np.take_along_axis(ranks, labels[ids], axis=1)
        tied = distances[:, K-1] == distances[:, K]
        print(f'queries={len(ids)} boundary_ties={tied.sum()} k={K}')
        # Oracle for these published IDs, not a rule available at query time.
        frontier = int(needed.max())
        sizes = np.bincount(labels, minlength=len(centers))
        visits = sizes[order].sum(axis=0, dtype=np.int64).cumsum()
        if visits[-1] != len(base) * len(queries):
            raise ValueError('full probe must visit every vector exactly once')
        print(f'first_full_coverage={frontier}')
        print('probes,covered,total,coverage,perfect,worst_row,worst_hits,untied_coverage,mean_candidates')
        steps = {1, 2, 4, 8, 16, 32, frontier, max(1, frontier - 1)}
        for p in sorted(steps):
            counts = (needed <= p).sum(axis=1)
            print(f'{p},{counts.sum()},{ids.size},{counts.mean()/K:.6f},{(counts == K).sum()},'
                  f'{counts.argmin()},{counts.min()},{counts[~tied].mean()/K:.6f},{visits[p-1]/len(queries):.2f}')
        if frontier > 1:
            extra = visits[frontier-1] - visits[frontier-2]
            gained = needed == frontier
            print(f'last_step_extra_candidates={extra} extra_hits={gained.sum()} '
                  f'queries_improved={gained.any(axis=1).sum()}')
        # Check actual returned IDs, not just the predicted membership, on a dispersed subset.
        # At K-boundary ties a different equally good ID may legitimately be returned.
        sample = np.flatnonzero(~tied)[::500]
        worst = np.where(tied, K + 1, (needed <= 4).sum(axis=1)).argmin()
        last = np.where(tied, 0, needed.max(axis=1)).argmax()
        sample = np.unique(np.append(sample, [worst, last]))
        write_vectors(root / 'sample.fvecs', queries[sample])
        for p in sorted({4, 8, frontier, max(1, frontier - 1)}):
            raw = subprocess.check_output([exe, 'search', 'idx', 'sample.fvecs', str(K), str(p)], cwd=root, text=True)
            actual = [set() for _ in sample]
            for row in csv.DictReader(io.StringIO(raw)):
                actual[int(row['query'])].add(int(row['id']))
            for q, found in zip(sample, actual):
                expected = set(ids[q, needed[q] <= p])
                if len(found) != K or found.intersection(ids[q]) != expected:
                    raise ValueError(f'candidate/CLI disagreement at query {q}, probes={p}')
            print(f'CLI verified probes={p} queries={len(sample)} including untied worst@4={worst} deepest={last}')


if __name__ == '__main__':
    main()
