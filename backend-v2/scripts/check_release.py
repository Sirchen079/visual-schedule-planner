"""核对当前版本的 Windows NSIS 更新文件，并写入发布用的 SHA256SUMS.txt。"""
from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path

import yaml


def _check_blocks(installer: Path, index: Path) -> int:
    """electron-builder 的 v2 单文件差分索引，每块使用 18 字节 BLAKE2b 摘要。"""
    with gzip.open(index, 'rb') as stream:
        mapping = json.load(stream)
    if mapping['version'] != '2' or len(mapping['files']) != 1:
        raise ValueError('需要 NSIS 单文件 v2 差分索引')
    file = mapping['files'][0]
    sizes, checksums = file['sizes'], file['checksums']
    if (file['offset'] != 0 or len(sizes) != len(checksums)
            or sum(sizes) != installer.stat().st_size or not all(n > 0 for n in sizes)):
        raise ValueError('差分索引中的分块与安装包长度不符')
    with installer.open('rb') as stream:
        for i, (n, expected) in enumerate(zip(sizes, checksums, strict=True)):
            digest = hashlib.blake2b(stream.read(n), digest_size=18).digest()
            if base64.b64encode(digest).decode() != expected:
                raise ValueError(f'差分索引第 {i + 1} 块与安装包不符')
    return len(sizes)


def check_release(root: Path) -> Path:
    version = (root / 'VERSION').read_text(encoding='utf-8').strip()
    dist = root / 'electron-v2' / 'dist'
    installer = dist / f'zhishi-Setup-{version}.exe'
    index = dist / f'{installer.name}.blockmap'
    manifest = dist / 'latest.yml'
    info = yaml.safe_load(manifest.read_text(encoding='utf-8'))
    if info['version'] != version or len(info['files']) != 1:
        raise ValueError('更新清单版本或安装包数量不符')
    target = info['files'][0]
    if not (info['path'] == target['url'] == installer.name):
        raise ValueError('更新清单中的安装包名称不符')
    if target['size'] != installer.stat().st_size:
        raise ValueError('更新清单中的安装包大小不符')
    with installer.open('rb') as stream:
        sha512 = base64.b64encode(hashlib.file_digest(stream, 'sha512').digest()).decode()
    if not (info['sha512'] == target['sha512'] == sha512):
        raise ValueError('更新清单中的安装包 SHA-512 不符')
    blocks = _check_blocks(installer, index)

    lines = []
    for path in (installer, index, manifest):
        with path.open('rb') as stream:
            checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
        lines.append(f'{checksum}  {path.name}\n')
    output = dist / 'SHA256SUMS.txt'
    output.write_text(''.join(lines), encoding='ascii', newline='\n')
    print(f'{installer.name} · {target["size"]} bytes · {blocks} blocks OK')
    return output


if __name__ == '__main__':
    print(check_release(Path(__file__).resolve().parents[2]))
