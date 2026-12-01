"""Merge only the reviewed zoom/filter edits into the current deployed files."""
import difflib
import hashlib
import io
import json
import subprocess
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "search_index/qa/chart-zoom-2026-10-25"
OUT = ROOT / "deploy/oci/dist"
RELEASE = "chart-viewport-20261025"
PATHS = {**{n: "search_index/web_assets/"+n for n in ("app.js", "index.html", "style.css", "explorer.js")},
         "chart-renderer.js": "tools/json-chart-renderer.js", "search.py": "search_index/search.py"}


def replace_once(text, old, new):
    assert text.count(old) == 1, "Changed or ambiguous deployment context: " + old[:90]
    return text.replace(old, new, 1)


def inline_edits(name, text):
    if name == "app.js":
        for old,new in (("`${song.bpm} BPM`", "`BPM ${song.bpm}`"),
                        ("hold_mode:$('hold-mode').value", "hold_mode:'strict'"),
                        ("slower:$('slower').checked, ", ""),
                        ("document.createTextNode('정확한 배열 찾기 ')", "document.createTextNode('검색 ')")):
            text=replace_once(text,old,new)
    elif name == "index.html":
        after=(QA/(name+'.after')).read_text(encoding='utf-8')
        start=after.index('<div class="preview-zoom"')
        zoom=after[start:after.index('</div>',start)+6]
        for old,new in (("정확한 배열 찾기 <span>","검색 <span>"),
            ('<output id="preview-info"',zoom+'<output id="preview-info"'),
            ('<label>홀드 조건<select id="hold-mode"><option value="strict">유지·종료까지 일치</option><option value="relaxed">홀드 조건 완화</option></select></label>', ''),
            ('<option value="none">노브 없는 구절</option><option value="same">활성·직각 시점 일치</option>', '<option value="color">색 일치</option><option value="exact">완전 일치</option>'),
            ('<label><input type="checkbox" id="slower"> 입력 간격이 더 느린 구절만</label>','')):
            text=replace_once(text,old,new)
    return text


def main():
    content, expected, diff = {}, {}, []
    for name,path in PATHS.items():
        if name=='search.py':
            original=subprocess.check_output(['ssh','-o','BatchMode=yes','-o','ConnectTimeout=15',
                '-o','StrictHostKeyChecking=yes','-o','IdentitiesOnly=yes','-i',
                'C:/Users/Manig/Oracle_SSH_Key/ssh-key-2026-10-24.key','opc@168.138.45.225',
                'sudo -n cat /opt/sdvx-helper/search_index/search.py'])
        else:
            with urllib.request.urlopen('https://sdvxhelper.duckdns.org/'+('' if name=='index.html' else name),timeout=30) as response:
                original=response.read()
        live=original.decode('utf-8').replace('\r\n','\n')
        before=(QA/(name+'.before')).read_text(encoding='utf-8')
        after=(ROOT/path).read_text(encoding='utf-8')
        (QA/(name+'.after')).write_bytes(after.encode('utf-8'))
        before=inline_edits(name,before)
        merged=inline_edits(name,live)
        for group in difflib.SequenceMatcher(None,before.splitlines(True),after.splitlines(True),autojunk=False).get_grouped_opcodes(1):
            a,b=before.splitlines(True),after.splitlines(True)
            old=''.join(a[group[0][1]:group[-1][2]])
            new=''.join(b[group[0][3]:group[-1][4]])
            merged=replace_once(merged,old,new)
        updated=original if merged==live else merged.encode('utf-8')
        if name.endswith('.py'):compile(merged,name,'exec')
        content[path]=updated;expected[path]=hashlib.sha256(original).hexdigest()
        (QA/(name+'.release')).write_bytes(updated)
        diff.extend(difflib.unified_diff(live.splitlines(True),merged.splitlines(True),fromfile='live/'+name,tofile='release/'+name))
    manifest={'release':RELEASE,'files':{p:hashlib.sha256(b).hexdigest() for p,b in content.items()},'expected_remote':expected}
    raw=(json.dumps(manifest,indent=2)+'\n').encode()
    with tarfile.open(OUT/(RELEASE+'.tar.gz'),'w:gz') as tar:
        for path,data in {**content,'patch-manifest.json':raw}.items():
            info=tarfile.TarInfo(path);info.size=len(data);info.mode=0o640;tar.addfile(info,io.BytesIO(data))
    (OUT/(RELEASE+'-manifest.json')).write_bytes(raw)
    (OUT/(RELEASE+'.diff')).write_text(''.join(diff),encoding='utf-8')
    print('Built scoped chart zoom and knob filter deployment:',OUT/(RELEASE+'.tar.gz'))


if __name__=='__main__':main()
