"""Add the Charter of the United Nations, as the United Nations publishes it, as a reference text.

Run from the repository root, with standard-library Python 3.10 or later:

    python -X utf8 tools/constitution/uncharter.py --src DIR --lang fr --slug SLUG --named "<provision>"            # fetch, check, write
    python -X utf8 tools/constitution/uncharter.py --src DIR --lang fr --slug SLUG --named "<provision>" --commit   # ... and commit

What it does:

1. Fetches the Charter's full-text page on un.org in the given language (PAGES) into DIR (unless already there).
2. Cuts the page at its headings: the introductory note (note.md), the preamble (preamble.md) and Articles 1 to
   111 (art-001.md ... art-111.md). A Chapter heading and a sub-heading (Composition, Vote, ...) are written as
   `## ` lines at the top of the Article that follows them. Paragraphs and list items are one line each; numbered
   list items get the number or letter the page displays ("1. ", "a. ").
3. Checks that the files, read in order and without the added list numbers, hold exactly the page's text from
   the introductory note to the end of Article 111 (letters and digits; markup and whitespace aside), and that
   there are 111 Articles.
4. Writes international/charter-of-the-united-nations/README.md naming the instrument, its signature (26 June 1945)
   and entry into force (24 October 1945), the source and its sha256, and the provision of the constitution
   that names it.
5. --commit: one commit on HEAD, authored by the United Nations Conference on International Organization,
   dated 1970-01-01 (the earliest date git keeps; the true date is in the `In-force:` trailer), `Kind: reference`;
   committer Lexifina <SLUG-law@lexifina.com>, dated now, never earlier than HEAD's committer date.
"""
import argparse
import datetime as dt
import hashlib
import html
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path.cwd()
PAGES = {l: f'https://www.un.org/{l}/about-us/un-charter/full-text' for l in ('en', 'fr', 'es', 'ar', 'ru', 'zh')}
TITLES = {'fr': 'Charte des Nations Unies', 'en': 'Charter of the United Nations', 'es': 'Carta de las Naciones Unidas'}
DIR = 'international/charter-of-the-united-nations'
ART = re.compile(r'^(?:Article|Artículo|Статья|المادة)\s*\d+|^第.+条')


def clean(s: str) -> str:
    return re.sub(r'[ \t\r\n]+', ' ', html.unescape(re.sub(r'<[^>]+>', '', s)).replace('\xa0', ' ')).strip()


def lines_of(frag: str) -> tuple:
    """(lines to write, lines without the added list numbers)."""
    out, plain, stack = [], [], []
    for m in re.finditer(r'<(/?)(ol|li|p|h\d)\b([^>]*)>|([^<]+|<(?!/?(?:ol|li|p|h\d)\b)[^>]*>)', frag):
        pass
    # simple block walk
    tokens = re.split(r'(<ol[^>]*>|</ol>|<li[^>]*>|</li>|<p[^>]*>|</p>|<h\d[^>]*>|</h\d>|<br\s*/?>)', frag)
    buf, prefix = [], ''
    counters = []

    def flush():
        nonlocal buf, prefix
        s = clean(''.join(buf))
        if s:
            out.append(prefix + s)
            plain.append(s)
        buf, prefix = [], ''

    for tok in tokens:
        if re.match(r'<ol', tok):
            flush()
            counters.append(['latin' if 'latin' in tok else 'decimal', 0])
        elif tok == '</ol>':
            flush()
            counters.pop()
        elif re.match(r'<li', tok):
            flush()
            counters[-1][1] += 1
            kind, n = counters[-1]
            prefix = f'{n}. ' if kind == 'decimal' else f'{chr(96 + n)}. '
        elif re.match(r'</li>|<p|</p>|<h\d|</h\d>|<br', tok):
            p = prefix
            flush()
            prefix = '' if not re.match(r'<p|<h|<br', tok) else ''
        else:
            buf.append(tok)
    flush()
    return out, plain


def keep(s: str) -> str:
    return re.sub(r'[\W_]', '', s)


def git(*a, env=None):
    return subprocess.run(['git', *a], cwd=ROOT, capture_output=True, text=True, check=True, env=env).stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True, type=Path)
    ap.add_argument('--lang', required=True)
    ap.add_argument('--named', required=True)
    ap.add_argument('--slug', required=True)
    ap.add_argument('--tz', default='+00:00')
    ap.add_argument('--commit', action='store_true')
    a = ap.parse_args()
    url = PAGES[a.lang]
    a.src.mkdir(parents=True, exist_ok=True)
    f = a.src / f'charter-{a.lang}.html'
    if not f.exists():
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=120) as r:
            f.write_bytes(r.read())
    raw = f.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    t = raw.decode('utf-8')
    heads = list(re.finditer(r'<h([23])[^>]*>(.*?)</h\1>', t, re.S))
    arts = [i for i, m in enumerate(heads) if ART.match(clean(m.group(2)))]
    if len(arts) != 111:
        sys.exit(f'{len(arts)} Articles found')
    first = arts[0]
    # the introductory note and the preamble: the two h2 headings before the first Chapter
    h2 = [i for i, m in enumerate(heads[:first]) if m.group(1) == '2']
    note_i, pre_i, chap_i = h2[-3], h2[-2], h2[-1]
    end = heads[arts[-1]].end() + re.search(r'<h[1-6]|</div>', t[heads[arts[-1]].end():]).start()
    files, plain_all = {}, []

    def unit(name, title, body_from, body_to, pre_heads=()):
        out, plain = [], []
        for h in pre_heads:
            out.append('## ' + clean(h.group(2)))
            plain.append(clean(h.group(2)))
        o, p = lines_of(t[body_from:body_to])
        files[name] = '\n'.join(['# ' + title] + out + o) + '\n'
        plain_all.extend(plain + [title] + p)  # the page prints the headings before the Article

    unit('note.md', clean(heads[note_i].group(2)), heads[note_i].end(), heads[pre_i].start())
    pre_o, pre_p = lines_of(t[heads[pre_i].end():heads[chap_i].start()])
    files['preamble.md'] = '\n'.join(['# ' + clean(heads[pre_i].group(2))] + pre_o) + '\n'
    plain_all.extend([clean(heads[pre_i].group(2))] + pre_p)
    prev = chap_i
    for k, i in enumerate(arts):
        pending = [m for m in heads[prev:i] if not ART.match(clean(m.group(2)))]
        nxt = arts[k + 1] if k + 1 < len(arts) else None
        stop = heads[nxt].start() if nxt is not None else end
        # sub-headings between this Article and the next belong to the next one
        inner = [j for j in range(i + 1, nxt if nxt is not None else len(heads)) if heads[j].start() < stop]
        body_to = heads[inner[0]].start() if inner else stop
        unit(f'art-{k + 1:03d}.md', clean(heads[i].group(2)), heads[i].end(), body_to, pending)
        prev = i + 1
    want = keep(clean(t[heads[note_i].start():end]))
    got = keep(''.join(plain_all))
    print(f'{len(files)} files; whole text equal to the page: {got == want}')
    if got != want:
        for n in range(0, min(len(got), len(want)), 200):
            if got[n:n + 200] != want[n:n + 200]:
                print("differs near:", got[n:n + 300], "|", want[n:n + 300])
                break
        sys.exit(1)
    out = ROOT / DIR
    out.mkdir(parents=True, exist_ok=True)
    for n, v in files.items():
        (out / n).write_text(v, encoding='utf-8', newline='\n')
    title = TITLES.get(a.lang, TITLES['en'])
    (out / 'README.md').write_text(
        f'# {title}\n\n{title} (Charter of the United Nations), signed at San Francisco on 26 June 1945, in force '
        '24 October 1945, with the amendments the United Nations notes in its introductory note (note.md).\n\n'
        f'A reference text: it is not a law of this state; the constitution names it ({a.named}).\n\n'
        '- Files: `note.md` (the introductory note), `preamble.md`, `art-001.md` to `art-111.md`; Chapter headings '
        'are `##` lines in the first Article of each Chapter.\n'
        f'- Source: {url} (sha256 `{sha}`), retrieved {dt.date.today().isoformat()}.\n'
        '- Reproduce: `tools/constitution/uncharter.py` (see its docstring).\n', encoding='utf-8', newline='\n')
    tools = ROOT / 'tools' / 'constitution'
    tools.mkdir(parents=True, exist_ok=True)
    me = Path(__file__).resolve()
    if me != (tools / 'uncharter.py').resolve():
        (tools / 'uncharter.py').write_bytes(me.read_bytes())
    if a.commit:
        floor = int(git('log', '-1', '--format=%ct', 'HEAD').strip())
        now = max(int(dt.datetime.now(dt.timezone.utc).timestamp()), floor)
        email = f'{a.slug}-law@lexifina.com'
        env = dict(os.environ, GIT_AUTHOR_NAME='United Nations Conference on International Organization',
                   GIT_AUTHOR_EMAIL='un-charter-1945@un.org.invalid', GIT_AUTHOR_DATE=f'1970-01-01T12:00:00{a.tz}',
                   GIT_COMMITTER_NAME='Lexifina', GIT_COMMITTER_EMAIL=email, GIT_COMMITTER_DATE=f'{now} +0000')
        git('add', DIR, 'tools/constitution/uncharter.py')
        msg = (f'International: {title} (reference text)\n\n'
               f'The Charter of the United Nations (signed 26 June 1945, in force 24 October 1945), as the United '
               f'Nations publishes it; named by the constitution ({a.named}).\n\n'
               f'In-force: 1945-10-24\nSource: {url}\nKind: reference\n')
        git('-c', 'user.name=Lexifina', '-c', f'user.email={email}', 'commit', '-q', '-m', msg, env=env)
        print(git('log', '-1', '--format=%H').strip())


if __name__ == '__main__':
    main()
