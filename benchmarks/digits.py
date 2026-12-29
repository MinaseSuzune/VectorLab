"""Read the public digits corpus from a scikit-learn 1.6.1 wheel, without installing it."""
import argparse
import csv
import gzip
import io
from pathlib import Path
import subprocess
import tempfile
import zipfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('exe', type=Path)
    parser.add_argument('wheel', type=Path)
    args = parser.parse_args()
    with zipfile.ZipFile(args.wheel) as archive:
        raw = gzip.decompress(archive.read('sklearn/datasets/data/digits.csv.gz'))
    data = [list(map(int, row)) for row in csv.reader(io.StringIO(raw.decode('ascii')))]
    if len(data) != 1797 or any(len(r) != 65 for r in data):
        raise ValueError('unexpected digits shape')
    allowed = {i for i, row in enumerate(data[:1600]) if row[-1] % 2 == 0}
    data = [r[:-1] for r in data]  # Exclude class labels from all distances.
    base, queries = data[:1600], data[1600:]
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for name, rows in [('base', base), ('queries', queries)]:
            (root / name).write_text(''.join(' '.join(map(str, r)) + '\n' for r in rows))
        exe = args.exe.resolve()
        subprocess.run([exe, 'build', 'base', '32', 'index'], cwd=root, check=True)
        answer = subprocess.check_output([exe, 'search', 'index', 'queries', '10', '0'], cwd=root, text=True)
        rows = list(csv.DictReader(io.StringIO(answer)))
        if len(rows) != 10 * len(queries):
            raise ValueError('unexpected number of hits')
        truth = []
        for i, q in enumerate(queries):
            ranked = sorted((sum((a-b)**2 for a,b in zip(q, x)), j) for j,x in enumerate(base))
            expected = ranked[:10]
            truth.append([j for _, j in ranked if j in allowed][:10])
            actual = [(float(r['squared_distance']), int(r['id'])) for r in rows[i*10:i*10+10] if int(r['query']) == i]
            if actual != expected:
                raise ValueError(f'Flat mismatch on query {i}')
        print('Flat validated against independent integer full sort: 197 queries x 10 hits', flush=True)
        subprocess.run([exe, 'bench', 'index', 'queries', '10'], cwd=root, check=True)
        (root / 'even.ids').write_text(' '.join(map(str, sorted(allowed))))
        print(f'Filter: {len(allowed)} base rows with even class labels; all {len(queries)} queries')
        print('strategy,probes,hits,total,full_lists,perfect_lists,empty_lists')
        for probes in (0, 4, 8, 32):
            for stage in ('post', 'pre'):
                cmd = [exe, 'search', 'index', 'queries', '10', str(probes)]
                if stage == 'pre':
                    cmd.append('even.ids')
                output = subprocess.check_output(cmd, cwd=root, text=True)
                found = [[] for _ in queries]
                for row in csv.DictReader(io.StringIO(output)):
                    i, j = int(row['query']), int(row['id'])
                    if j in allowed:
                        found[i].append(j)
                    elif stage == 'pre':
                        raise ValueError(f'ineligible ID {j} returned at query {i}')
                if stage == 'pre' and probes in (0, 32) and found != truth:
                    raise ValueError('filtered exact result disagrees with independent full sort')
                matches = sum(len(set(a).intersection(b)) for a, b in zip(found, truth))
                full = sum(len(a) == 10 for a in found)
                perfect = sum(a == b for a, b in zip(found, truth))
                print(f'{stage},{probes},{matches},{len(queries)*10},{full},{perfect},{found.count([])}')


if __name__ == '__main__':
    main()
