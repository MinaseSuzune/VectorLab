"""Check Flat and partial IVF against a full sort independent of the C++ heap."""
import csv
from pathlib import Path
import random
import struct
import subprocess
import sys
import tempfile

SEED = 271227
MAGIC = 0x31424C56
DIMS = (1, 2, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129)
RANDOM_BASE_COUNT = 108
BASE_COUNT = 112
GROUPS = 7
FILTER_CONFIGS = ((1, 1), (2, 10), (11, 16), (113, 5))
PROBES_LIST = (0, 1, 3, 7)


def rand_vec(rng, dim):
    return [rng.randint(-32, 32) / 8 for _ in range(dim)]


def sq_dist(a, b):
    return sum((x - y) * (x - y) for x, y in zip(a, b))


def write_vectors(path, rows):
    path.write_text(''.join(' '.join(map(str, row)) + '\n' for row in rows))


def read_index(path, dim):
    data = path.read_bytes()
    if struct.unpack_from('<4I', data) != (MAGIC, dim, BASE_COUNT, GROUPS):
        raise ValueError('unexpected VLB1 header')
    offset = 16 + BASE_COUNT * dim * 4
    centers = [struct.unpack_from(f'<{dim}f', data, offset + g * dim * 4) for g in range(GROUPS)]
    labels = struct.unpack_from(f'<{BASE_COUNT}I', data, offset + GROUPS * dim * 4)
    return centers, labels


def verify_all(exe):
    rng = random.Random(SEED)
    checked = hits = empty = 0
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for dim in DIMS:
            base = [rand_vec(rng, dim) for _ in range(RANDOM_BASE_COUNT)]
            base.extend([base[0], base[0], base[3], [-x for x in base[0]]])
            queries = [base[0], base[3], [0] * dim] + [rand_vec(rng, dim) for _ in range(7)]
            write_vectors(root / 'base', base)
            write_vectors(root / 'queries', queries)
            index = f'{dim}.vlb'
            subprocess.run([exe, 'build', 'base', str(GROUPS), index], cwd=root,
                           check=True, stdout=subprocess.DEVNULL, timeout=10)
            centroids, labels = read_index(root / index, dim)
            # Precompute and pre-sort distances once per dimension across all configs.
            ranked_points = [
                sorted((sq_dist(q, base[i]), i, labels[i]) for i in range(BASE_COUNT))
                for q in queries
            ]
            ranked_groups = [
                [g for _, g in sorted((sq_dist(q, centroids[g]), g) for g in range(GROUPS))]
                for q in queries
            ]

            for m, k in FILTER_CONFIGS:
                (root / 'allow').write_text(' '.join(map(str, range(0, BASE_COUNT, m))))
                for probes in PROBES_LIST:
                    out = subprocess.check_output([exe, 'search', index, 'queries', str(k),
                                                   str(probes), 'allow'], cwd=root, text=True, timeout=10)
                    rows = csv.reader(out.splitlines())
                    if next(rows) != ['query', 'id', 'squared_distance']:
                        raise ValueError('unexpected search header')
                    actual = [(int(i), int(j), float(d)) for i, j, d in rows]
                    expected = []
                    for i, ranked in enumerate(ranked_points):
                        selected = ranked_groups[i][:probes]
                        best = [(i, j, d) for d, j, g in ranked
                                if j % m == 0 and (not probes or g in selected)][:k]
                        expected.extend(best)
                        empty += not best
                    # Multiples of 1/8 give exactly representable squared distances.
                    if actual != expected:
                        raise AssertionError(f'dim={dim} m={m} k={k} probes={probes}: results differ')
                    if probes == 3 and m in (2, 113):
                        packed = subprocess.check_output([exe, 'search', index, 'queries', str(k), str(probes),
                                                          'allow', '--packed', '--threads', '3'],
                                                         cwd=root, text=True, timeout=10)
                        if packed != out:
                            raise AssertionError(f'dim={dim} m={m} k={k}: packed batch differs')
                    checked += len(queries)
                    hits += len(actual)
    print(f'checked_queries={checked} checked_results={hits} empty_results={empty}')


if __name__ == '__main__':
    verify_all(Path(sys.argv[1]).resolve())
