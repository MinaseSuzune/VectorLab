"""Bundle the local Digits index and C++ reference searches into a portable demo."""
import argparse
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import struct
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def read_index(path):
    raw = path.read_bytes()
    if struct.unpack_from('<4I', raw) != (0x31424C56, 64, 1600, 32):
        raise ValueError('Expected a VLB1 Digits index: 1600 rows, 64 dimensions, 32 centers')
    offset = 16 + 1600 * 64 * 4
    values = struct.unpack_from('<102400f', raw, 16)
    if any(not v.is_integer() or not 0 <= v <= 16 for v in values):
        raise ValueError('Expected integer pixel values from 0 to 16')
    centers = struct.unpack_from('<2048f', raw, offset)
    labels = struct.unpack_from('<1600I', raw, offset + 2048 * 4)
    return dict(base=base64.b64encode(bytes(map(int, values))).decode(), centers=centers, labels=labels)


def reference(exe, idx, queries, p):
    text = subprocess.check_output([exe, 'search', idx, queries, '10', str(p)], text=True)
    hits = [[] for _ in range(197)]
    for row in csv.DictReader(io.StringIO(text)):
        hits[int(row['query'])].append(int(row['id']))
    if any(len(ids) != 10 for ids in hits):
        raise ValueError('Expected 10 results per query for this Digits index')
    return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--exe', type=Path, default=ROOT / 'build/vectorlab.exe')
    parser.add_argument('--data', type=Path, default=ROOT.parents[1] / 'data/VectorLab/digits')
    parser.add_argument('--out', type=Path, default=ROOT / 'VectorLab.html')
    args = parser.parse_args()
    idx, queries = args.data / 'digits.vlb', args.data / 'query.txt'
    data = read_index(idx)
    data['queries'] = [list(map(int, line.split())) for line in queries.read_text().splitlines()]
    if len(data['queries']) != 197 or any(len(q) != 64 or min(q) < 0 or max(q) > 16 for q in data['queries']):
        raise ValueError('Expected 197 Digits queries with 64 pixels each')
    refs = {p: reference(args.exe, idx, queries, p) for p in [0, 1, 2, 4, 8, 16, 32]}
    truth = [list(map(int, row.split())) for row in (args.data / 'truth.txt').read_text().splitlines()]
    if refs[0] != truth or refs[32] != truth:
        raise ValueError('Reference results disagree with the independent full sort')
    data['refs'] = refs
    data['indexHash'] = hashlib.sha256(idx.read_bytes()).hexdigest()[:12]
    template = (HERE / 'explore.html').read_text(encoding='utf-8')
    payload = json.dumps(data, separators=(',', ':'), allow_nan=False)
    if template.count('/*DIGITS*/') != 1:
        raise ValueError('Expected exactly one data marker')
    args.out.write_text(template.replace('/*DIGITS*/', payload), encoding='utf-8')
    print(f'{args.out}: {args.out.stat().st_size} bytes, {len(refs)*197} reference searches')


if __name__ == '__main__':
    main()
