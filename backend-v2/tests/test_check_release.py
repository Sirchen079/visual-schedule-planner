"""发布校验使用人工分块，覆盖索引长度正确但内容来自另一份安装包的情况。"""
import base64
import gzip
import hashlib
import json
import sys
from pathlib import Path

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from check_release import check_release


@pytest.fixture
def files(tmp_path):
    (tmp_path / 'VERSION').write_text('1.2.3\n')
    dist = tmp_path / 'electron-v2' / 'dist'
    dist.mkdir(parents=True)
    installer = dist / 'zhishi-Setup-1.2.3.exe'
    chunks = [b'first', b'second test chunk']
    installer.write_bytes(b''.join(chunks))
    digest = base64.b64encode(hashlib.sha512(installer.read_bytes()).digest()).decode()
    target = {'url': installer.name, 'size': installer.stat().st_size, 'sha512': digest}
    info = {'version': '1.2.3', 'files': [target], 'path': installer.name, 'sha512': digest}
    manifest = dist / 'latest.yml'
    manifest.write_text(yaml.safe_dump(info))
    checksums = [base64.b64encode(hashlib.blake2b(c, digest_size=18).digest()).decode() for c in chunks]
    blocks = {'offset': 0, 'sizes': list(map(len, chunks)), 'checksums': checksums}
    mapping = {'version': '2', 'files': [blocks]}
    index = dist / f'{installer.name}.blockmap'
    index.write_bytes(gzip.compress(json.dumps(mapping).encode()))
    return installer, index, manifest


def test_release_digest(files, tmp_path):
    output = check_release(tmp_path)
    assert output.read_bytes() == ''.join(
        f'{hashlib.sha256(f.read_bytes()).hexdigest()}  {f.name}\n' for f in files
    ).encode('ascii')


@pytest.mark.parametrize('field', ['version', 'path', 'size', 'sha512', 'blocks', 'contents'])
def test_inconsistent_release(files, tmp_path, field):
    installer, index, manifest = files
    info = yaml.safe_load(manifest.read_text())
    if field in ('version', 'path'):
        info[field] = 'other'
    elif field in ('size', 'sha512'):
        info['files'][0][field] = 1
    else:
        mapping = json.loads(gzip.decompress(index.read_bytes()))
        if field == 'blocks':
            mapping['files'][0]['sizes'][1] -= 1
        else:
            mapping['files'][0]['checksums'].reverse()
        index.write_bytes(gzip.compress(json.dumps(mapping).encode()))
    manifest.write_text(yaml.safe_dump(info))
    with pytest.raises(ValueError):
        check_release(tmp_path)
    assert not (installer.parent / 'SHA256SUMS.txt').exists()
