"""Package only the FX compound classification changes for the existing server."""
import hashlib
import json
import shutil
import tarfile
import tempfile
from pathlib import Path

from build_bundle import ROOT, sqlite_snapshot

FILES = ('search_index/similar.py', 'search_index/web_assets/explorer.js',
         'pattern_taxonomy/build.py', 'pattern_taxonomy/taxonomy.json', 'pattern_taxonomy/catalog.sqlite')
OUTPUT = ROOT / 'deploy/oci/dist/fx-compound-20261025.tar.gz'

def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()

with tempfile.TemporaryDirectory(prefix='sdvx-fx-compound-') as tmp:
    stage = Path(tmp)
    for name in FILES:
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if name.endswith('.sqlite'):
            sqlite_snapshot(ROOT / name, target)
        else:
            shutil.copy2(ROOT / name, target)
    manifest = {'name': 'FX compound chord classification', 'date_kst': '2026-10-25',
                'files': {name: sha(stage / name) for name in FILES},
                'expected_remote': {
                    'search_index/similar.py': '065f1ba7d329fd6330d0b9bb2395fce614fc6294be0a4a7aa332ba373872ad24',
                    'search_index/web_assets/explorer.js': 'b42ff5fca4fc38664165343368d57b52b1e7b03f7b72b45b54ef88456fa0cb55',
                    'pattern_taxonomy/build.py': 'fdbb4ca906c8aa4b01fd448a086b8805d1f69cf74ebd6694b47a2f74da50b821'}}
    (stage / 'patch-manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    with tarfile.open(OUTPUT, 'w:gz', compresslevel=1) as archive:
        for name in (*FILES, 'patch-manifest.json'):
            archive.add(stage / name, arcname=name)
    for name in FILES:
        if not name.endswith('.sqlite') and sha(ROOT / name) != manifest['files'][name]:
            raise RuntimeError('Source changed during packaging: '+name)
    OUTPUT.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
print(OUTPUT, OUTPUT.stat().st_size, sha(OUTPUT))
