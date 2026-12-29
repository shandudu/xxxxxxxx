"""Read-only comparison of repository frontend sources against a runtime checkout."""
import argparse
import hashlib
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SUFFIXES = {'.vue', '.ts', '.tsx', '.js', '.mjs', '.cjs', '.json', '.yaml', '.yml', '.css', '.scss', '.less'}


def compare(mirror: Path) -> list[str]:
    result = subprocess.run(['git', 'ls-files', '-z', '--cached', '--others', '--exclude-standard', 'frontend'],
                            cwd=ROOT, capture_output=True, check=True)
    files = sorted(set(result.stdout.decode().split('\0')) - {''})
    differences = []
    checked = 0
    for name in files:
        source = ROOT / name
        if source.suffix not in SOURCE_SUFFIXES:
            continue
        relative = source.relative_to(ROOT / 'frontend')
        target = mirror / relative
        checked += 1
        if not source.is_file() or not target.is_file():
            differences.append(str(relative))
            continue
        def digest(path):
            return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).digest()
        if digest(source) != digest(target):
            differences.append(str(relative))
    if not checked:
        raise RuntimeError('No frontend source files found')
    print(f'FRONTEND_SOURCE_CHECK files={checked} mismatches={len(differences)}')
    return differences


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mirror', type=Path, required=True)
    args = parser.parse_args()
    if not args.mirror.is_dir():
        parser.error('mirror directory does not exist')
    differences = compare(args.mirror.resolve())
    for path in differences:
        print(f'DIFF: {path}')
    return int(bool(differences))


if __name__ == '__main__':
    raise SystemExit(main())
