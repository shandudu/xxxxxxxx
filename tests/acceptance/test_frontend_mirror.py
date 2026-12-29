import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize('content', [b'export const x = 1;\r\n', b'export const x = 2;\n', None])
def test_frontend_mirror_detects_drift(monkeypatch, content):
    script = Path(__file__).resolve().parents[2] / 'scripts/validate_frontend_mirror.py'
    spec = importlib.util.spec_from_file_location('frontend_mirror', script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = Path(__file__).resolve().parent / 'virtual'
    source = root / 'frontend'
    mirror = root / 'runtime'
    monkeypatch.setattr(module, 'ROOT', root)
    monkeypatch.setattr(module.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(stdout=b'frontend/app.ts\0'))
    with monkeypatch.context() as filesystem:
        filesystem.setattr(Path, 'is_file', lambda path: path.parent == source or content is not None)
        filesystem.setattr(Path, 'read_bytes', lambda path: b'export const x = 1;\n' if path.parent == source else content)
        differences = module.compare(mirror)
    assert bool(differences) == (content != b'export const x = 1;\r\n')
