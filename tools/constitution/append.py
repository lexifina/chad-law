"""Appends the 2025 revision of the Constitution of Chad to the chad-law repository (append-only: new commits on top).

    python -X utf8 tools/constitution/append.py --repo DIR [--pdf FILE | --offline] [--date ISO] [--dry-run]

What it does:

1. Reads the Constitution de la République du Tchad (2023) as main holds it (constitution/, the Présidence's edition
   of June 2024, one file per article) from git, at the clone's HEAD, which must equal origin/main.
2. Applies the Loi constitutionnelle n° 001/PC/2025 du 3 octobre 2025 portant révision technique de la Constitution du
   29 décembre 2023 (promulgated by décret n° 2558/PR/2025; Journal officiel de la République du Tchad, 66e année, n° 10,
   octobre 2025, numéro spécial). The law quotes each article's old text ("ancien") and its new text ("nouveau"). The
   new texts are written out below (OPS), one entry per provision, mapped to this repository's files by the old text.
   The law numbers the articles as the official text does; this edition numbers them the same up to Art. 158, then law
   Art. 160-235 = Art. 161-236 here and law Art. 284-291 = Art. 283-290 here (see constitution/README.md).
3. Gate (needs `pdftotext` from poppler; skipped with --offline): fetches the JO pages (or reads --pdf), checks their
   sha256, extracts the text and checks that every new text below equals the law's "nouveau" text after whitespace
   normalisation (first letter's case and the corrections listed in FIXES aside), and that every mapped file is the
   repository article whose old wording best matches the law's "ancien" text.
4. Makes two commits with git plumbing (a temporary index; the working tree is moved with `git reset --keep`):
   - the revision, authored by the law, dated noon Africa/Ndjamena on its in-force day (2025-10-08, the day of
     promulgation; art. 2 of the law: in force from promulgation), Kind: constitution;
   - documentation: constitution/README.md and this script, authored by Lexifina.
   Committer: Lexifina <chad-law@lexifina.com>, at --date (default now; never before origin/main's committer date),
   the second commit one second later. Nothing is pushed: check, then `git push origin <sha>:refs/heads/main`.

Only the Python standard library is used (plus git, and pdftotext for the gate).
"""
import argparse
import datetime as dt
import difflib
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import urllib.request
from pathlib import Path

SLUG = 'chad'
COMMITTER = ('Lexifina', 'chad-law@lexifina.com')
SOURCE_URL = ('https://droit-et-politique-en-afrique.info/wp-content/uploads/2026/09/Loi-constitutionnelle-du-03-'
              'octobre-2025-portant-revision-technique-de-la-Constitution-du-29-decembre-2023_compressed.pdf')
SOURCE_SHA256 = 'b04d3cd54b7edd92aa5044d14714c34dc003bdbc9f80e72bd6dabfadad48e51b'
PROMULGATION_URL = 'https://presidence.td/constitution-le-chef-de-letat-promulgue-la-loi-fondamentale/24691/'
BASE_URL = 'https://presidence.td/wp-content/uploads/2024/06/Constitution.pdf'
RETRIEVED = '2026-12-09'
LAW = 'Loi constitutionnelle n° 001/PC/2025 du 3 octobre 2025'
LAW_SHORT = 'Loi constitutionnelle n° 001/PC/2025'
LAW_EMAIL = 'loi-constitutionnelle-001-pc-2025@td.invalid'
LAW_TITLE = 'portant révision technique de la Constitution du 29 décembre 2023'
ENACTED = '2025-10-03'
IN_FORCE = '2025-10-08'
AUTHOR_DATE = '2025-10-08T12:00:00+01:00'  # noon Africa/Ndjamena (UTC+1, no DST)
D = 'constitution/'

# Corrections of plain transcription faults of the JO pages (not words): (law article, as printed, as written here).
FIXES = [
    (159, "général 'près", 'général près'),
    (179, "de ('Assemblée", "de l'Assemblée"),
]

# One entry per provision: (law article or None, repository file, op, new paragraphs).
#   'text'   : the file's text becomes the new paragraphs (the law's new article in full);
#   'para'   : the paragraph equal to op[4] is replaced by the new paragraphs (the law's old article is that paragraph);
#   'remove' : the article is deleted; 'title': a title heading.
OPS = [
    (4, 'art-004.md', 'text', [
        "Les partis et les regroupements politiques concourent à l'expression du suffrage. Ils se forment librement et "
        "exercent leurs activités dans les conditions prévues par la loi et dans le respect des principes de la "
        "souveraineté nationale, de l'intégrité territoriale, de l'unité nationale et de la démocratie pluraliste.",
        "L'Etat contribue au financement des activités politiques des partis.",
        "Une loi détermine les conditions d'accès à ce financement.",
    ]),
    (8, 'art-008.md', 'text', [
        "L'emblème national est le drapeau tricolore : bleu, or, rouge à bandes verticales et à dimensions égales ; le "
        "bleu étant du côté de la hampe",
        "La devise de la République du Tchad est : Unité - Travail - Progrès.",
        "L'hymne national est : La Tchadienne.",
        "Les fêtes nationales sont :",
        "Le 28 novembre, jour de la proclamation de la République ;",
        "Le 11 août, jour de l'indépendance ;",
        "Le 1er décembre, journée de la liberté et de la démocratie.",
        "La capitale de la République du Tchad est : N'Djaména.",
    ]),
    (67, 'art-067.md', 'text', [
        "Le Président de la République est élu au suffrage universel direct pour un mandat de sept ans.",
        "Il est rééligible.",
    ]),
    (74, 'art-074.md', 'text', [
        "Le Conseil constitutionnel veille à la régularité du scrutin et proclame les résultats.",
        "Les résultats du scrutin font l'objet d'une proclamation provisoire.",
        "Si aucune contestation relative à la régularité des opérations électorales n'est déposée auprès du Conseil "
        "constitutionnel par l'un des candidats dans les cinq jours de la proclamation provisoire, le Conseil "
        "constitutionnel déclare le Président de la République définitivement élu.",
        "En cas de contestation, le Conseil constitutionnel est tenu de statuer dans les quinze jours de la proclamation "
        "provisoire. Sa décision emporte proclamation définitive ou annulation de l'élection.",
        "Si aucune contestation n'est soulevée dans le délai de cinq jours et si le Conseil constitutionnel estime que "
        "l'élection n'est entachée d'aucune irrégularité de nature à entrainer son annulation, il proclame l'élection du "
        "Président de la République dans les dix jours qui suivent l'expiration du délai de contestation.",
        "En cas d'annulation, il est procédé à un nouveau tour de scrutin dans le délai maximum de trois mois suivant la "
        "décision du Conseil constitutionnel.",
        "Le Président de la République en fonction continue d'assurer sa charge jusqu'à l'investiture du Président élu.",
    ]),
    (77, 'art-077.md', 'text', [
        "Les fonctions du Président de la République sont incompatibles avec toute autre fonction publique élective ou "
        "toute activité professionnelle lucrative ou syndicale.",
    ]),
    (87, 'art-087.md', 'text', [
        "Le Président de la République promulgue par décret les lois dans les quinze jours qui suivent la transmission au "
        "Gouvernement de la loi définitivement adoptée.",
        "Il peut, avant l'expiration de ce délai, demander au Parlement une nouvelle délibération de la loi ou de certains "
        "de ses articles.",
        "La nouvelle délibération, qui ne peut être refusée, suspend le délai de promulgation.",
        "En cas d'urgence, le délai de promulgation est ramené à huit jours.",
        "Si à l'expiration du délai de quinze jours qui suivent la transmission au Gouvernement de la loi définitivement "
        "adoptée, le Président de la République ne formule aucune demande de seconde lecture ou s'il ne saisit pas le "
        "Conseil constitutionnel, la loi transmise et non promulguée est réputée renvoyée au Parlement.",
    ]),
    (97, 'art-097.md', 'text', [
        "Les actes du Président de la République autres que ceux relatifs :",
        "- à la nomination du Premier ministre ; - à la dissolution de l'Assemblée nationale ; - au recours au "
        "référendum ; - à l'exercice des pouvoirs exceptionnels ; - aux messages par lui adressés au Parlement ; - à la "
        "saisine du Conseil constitutionnel ; - à la nomination du tiers (1/3) des sénateurs, des membres de la Cour "
        "suprême, du Conseil constitutionnel, de la Cour des comptes, de la Haute cour militaire, du Conseil économique, "
        "social, culturel et environnemental, de la Haute autorité des médias et de l'audiovisuel, de la Commission "
        "nationale des droits de l'Homme, du Haut conseil des chefferies traditionnelles, du Médiateur de la République, "
        "des membres des autorités administratives indépendantes, de l'Agence nationale de gestion des élections, de la "
        "Haute cour de justice et de la Présidence de la République ; - au droit de grâce ; - aux décrets simples ;",
        "sont contresignés par le Premier ministre et, le cas échéant, par les ministres responsables.",
    ]),
    (99, 'art-099.md', 'text', [
        "Le Gouvernement est composé d'un Premier ministre et des ministres.",
        "Il peut comprendre un Vice premier ministre, des ministres d'Etat, des ministres délégués et des Secrétaires "
        "d'Etat nommés sur proposition du Premier ministre.",
        "Il exécute la politique de la nation déterminée en Conseil des ministres.",
    ]),
    (113, 'art-113.md', 'text', [
        "Le mandat des députés est de six ans renouvelable.",
    ]),
    (119, 'art-119.md', 'text', [
        "Le Président de l'Assemblée nationale est élu au début de la première session pour la durée de la législature.",
        "Les autres membres du Bureau de l'Assemblée nationale sont élus pour une durée de trois ans.",
        "Ils sont rééligibles pour le reste de la législature.",
        "Toutefois, en cas de manquement constaté, les membres du Bureau peuvent être remplacés à l'issue d'un vote de "
        "deux tiers (2/3) de l'Assemblée nationale.",
        "En cas de vacance de poste dans le Bureau, pour quelle que cause que ce soit, il est procédé dans les vingt-un "
        "jours qui suivent à de nouvelles élections pour pourvoir ce poste.",
    ]),
    (120, 'art-120.md', 'text', [
        "Le Président du Sénat est élu au début de la première session pour la durée de la législature.",
        "Les autres membres du Bureau du Sénat sont élus pour une période de trois ans.",
        "Ils sont rééligibles pour le reste de la législature.",
        "Toutefois, en cas de manquement constaté, les membres du bureau du Sénat peuvent être remplacés à l'issue d'un "
        "vote des deux tiers (2/3) de leur Assemblée.",
        "En cas de vacance de poste dans le Bureau du Sénat, pour quelle que cause que ce soit, il est procédé dans les "
        "vingt-un jours qui suivent à des nouvelles élections pour pouvoir ce poste.",
    ]),
    (159, 'art-159.md', 'para', [
        "Le Président de la Cour suprême préside le Conseil supérieur de la magistrature.",
        "Le Procureur général près la Cour suprême en est le Vice-président.",
    ], "Le Président de la Cour suprême préside le Conseil supérieur de la magistrature."),
    (160, 'art-161.md', 'text', [
        "Le Conseil supérieur de la magistrature propose les nominations des magistrats du siège.",
        "Le ministre de la justice propose les nominations des magistrats du parquet après avis du Conseil supérieur de "
        "la magistrature.",
        "Le Conseil supérieur de la magistrature statue sur les avancements des magistrats.",
    ]),
    (162, 'art-163.md', 'text', [
        "La discipline et la responsabilité des magistrats à tous les niveaux relèvent du Conseil supérieur de la "
        "magistrature.",
        "Le Conseil de discipline est présidé exclusivement par le Président de la Cour suprême.",
        "Le Président du Conseil supérieur de la magistrature et le ministre de la justice reçoivent les plaintes et "
        "doléances des justiciables relatives au fonctionnement de la justice.",
        "Le Conseil supérieur de la magistrature présente au Président de la République et au Parlement un rapport annuel "
        "de ses activités.",
    ]),
    (167, 'art-168.md', 'text', [
        "La Cour suprême est composée de quarante-et-un membres dont un Président, vingt conseillers titulaires et vingt "
        "conseillers référendaires.",
        "Le Président de la Cour suprême est choisi parmi les hauts magistrats de l'ordre judiciaire.",
        "Il est nommé par décret du Président de la République après avis des Présidents de l'Assemblée nationale et du "
        "Sénat.",
        "Les conseillers titulaires et les conseillers référendaires sont choisis parmi les hauts magistrats de l'ordre "
        "judiciaire et parmi les spécialistes du droit public.",
    ]),
    (179, 'art-180.md', 'text', [
        "Le Conseil constitutionnel, à la demande du Président de la République, du Premier ministre, du Président du "
        "Sénat, du Président de l'Assemblée nationale ou d'au moins un dixième (1/10) des membres de l'Assemblée "
        "nationale ou du Sénat, se prononce sur la constitutionnalité d'une loi avant sa promulgation.",
        "En cas de conflits d'attributions entre les institutions de l'État et dans le cadre de ses pouvoirs de régulation "
        "du fonctionnement des institutions de l'État et de l'activité des pouvoirs publics, le Conseil constitutionnel "
        "peut également être saisi par le Président de la République, le Premier ministre et les Présidents des "
        "institutions.",
        "Le Conseil constitutionnel peut aussi être saisi par les Présidents des exécutifs des Collectivités autonomes en "
        "cas de conflits d'attributions entre l'État et ces Collectivités autonomes.",
    ]),
    (186, 'art-187.md', 'text', [
        "La Cour des comptes est composée de trente et-un membres dont un président, vingt conseillers titulaires et dix "
        "conseillers référendaires.",
        "Le Président de la Cour des comptes est choisi parmi les spécialistes du droit budgétaire ou de la comptabilité "
        "publique.",
        "Il est nommé par décret du Président de la République après avis du Président de l'Assemblée nationale et du "
        "Président du Sénat.",
        "Les conseillers titulaires et les conseillers référendaires sont désignés parmi les spécialistes de gestion, de "
        "l'économie, de la fiscalité, du droit budgétaire et de la comptabilité et les hauts magistrats de l'ordre "
        "judiciaire.",
    ]),
    (187, 'art-188.md', 'text', [
        "Les membres de la Cour des comptes sont désignés pour un mandat de six ans renouvelable.",
    ]),
    (196, 'art-197.md', 'remove', None),
    (217, 'art-218.md', 'text', [
        "La Haute autorité des médias et de l'audiovisuel a pour mission de réguler les activités relatives à "
        "l'information et à la communication et de garantir la liberté d'expression et de la communication.",
        "Elle exerce sa compétence sur les médias audiovisuels, la presse écrite, les médias électroniques publics et "
        "privés et les blogs.",
        "Ses décisions sont susceptibles de recours devant les juridictions compétentes.",
        "Elle présente au Président de la République et au Parlement un rapport annuel d'activités.",
    ]),
    (None, 'titre-016.md', 'title', ['TITRE XVI : DE LA MEDIATURE DE LA REPUBLIQUE']),
    (231, 'art-232.md', 'text', [
        "Il est institué une autorité dénommée « Médiature de la République ».",
    ]),
    (232, 'art-233.md', 'text', [
        "La Médiature de la République est une autorité administrative indépendante, investie d'une mission de service "
        "public de médiation.",
        "La Médiature de la République est placée sous l'autorité d'un Médiateur de la République.",
    ]),
    (233, 'art-234.md', 'text', [
        "La Médiature de la République participe au règlement pacifique des conflits et reçoit les réclamations "
        "concernant le fonctionnement de l'Administration publique, des Collectivités autonomes, des établissements "
        "publics et de tout organisme investi d'une mission de service public.",
    ]),
    (234, 'art-235.md', 'text', [
        "Le Médiateur de la République est nommé par décret du Président de la République.",
        "Il est choisi parmi les hautes personnalités jouissant d'une probité morale, d'une expérience avérée dans "
        "l'Administration publique et d'une connaissance approfondie de la société tchadienne.",
        "Il présente au Président de la République et au Parlement un rapport annuel d'activités.",
    ]),
    (235, 'art-236.md', 'text', [
        "Une loi détermine les attributions, les règles d'organisation, de fonctionnement des services et les modalités "
        "de saisine de la Médiature de la République.",
    ]),
    (284, 'art-283.md', 'text', [
        "Les articles 284, 285, 286, 287, 289, 290 et 291 du TITRE XXIII relatif aux dispositions transitoires et "
        "finales de la Constitution du 29 décembre 2023 ainsi que toutes les dispositions antérieures contraires sont "
        "abrogées.",
    ]),
    (285, 'art-284.md', 'text', [
        "En cas de force majeure n'ayant permis l'organisation de la consultation électorale en vue du renouvellement de "
        "la mandature, l'institution concernée continue d'assumer ses charges jusqu'à l'installation de l'institution "
        "élue.",
    ]),
    (286, 'art-285.md', 'text', [
        "La législation en vigueur, non contraire à la présente Constitution, reste applicable.",
    ]),
    (287, 'art-286.md', 'remove', None),
    (289, 'art-288.md', 'remove', None),
    (290, 'art-289.md', 'remove', None),
    (291, 'art-290.md', 'remove', None),
]

# Préambule, list "En conséquence, Nous, Peuple tchadien :" (the law's 12th paragraph): "corruption" out of the 6th dash;
# the two formulations become its 7th and 9th dashes.
PREAMBLE_OLD_6 = "l'injustice, la corruption, la concussion,"
PREAMBLE_NEW_6 = "l'injustice, la concussion,"
PREAMBLE_INSERT = [
    (7, "- proclamons solennellement notre engagement à combattre la corruption sous toutes ses formes pour renforcer "
        "notre gouvernance politique et économique ;"),
    (9, "- affirmons solennellement notre souveraineté pleine et entière et notre volonté inébranlable à décider "
        "librement de notre avenir, du choix de nos institutions et de nos options stratégiques de développement sans "
        "ingérence étrangère ;"),
]


def git(repo, *args, env=None, input=None):
    r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, env=env, input=input)
    if r.returncode:
        sys.exit(f'git {" ".join(args)}: {r.stderr.decode(errors="replace").strip()}')
    return r.stdout


def norm(t):
    t = unicodedata.normalize('NFC', t).replace('’', "'").replace(' ', ' ').replace(' ', ' ')
    t = re.sub(r'\s+', ' ', t).strip()
    return t[:1].lower() + t[1:]


def art_label(name):
    m = re.fullmatch(r'art-(\d+)\.md', name)
    if m:
        return f'Art. {int(m.group(1))}'
    m = re.fullmatch(r'titre-(\d+)\.md', name)
    return f'TITRE {roman(int(m.group(1)))}' if m else 'Préambule'


def roman(n):
    out = ''
    for v, s in ((10, 'X'), (9, 'IX'), (5, 'V'), (4, 'IV'), (1, 'I')):
        while n >= v:
            out, n = out + s, n - v
    return out


def apply(base):
    """base: {file name: text}. Returns {file name: new text or None (removed)}."""
    out = {}
    for op in OPS:
        law_n, f, kind, paras = op[:4]
        old = base[f]
        head = old.split('\n', 1)[0]
        if kind == 'remove':
            out[f] = None
        elif kind == 'title':
            out[f] = f'# {paras[0]}\n'
        elif kind == 'text':
            out[f] = head + '\n' + '\n'.join(paras) + '\n'
        elif kind == 'para':
            lines = old.rstrip('\n').split('\n')
            if lines.count(op[4]) != 1:
                sys.exit(f'{f}: paragraph to replace not found once')
            i = lines.index(op[4])
            out[f] = '\n'.join(lines[:i] + paras + lines[i + 1:]) + '\n'
    lines = base['preambule.md'].rstrip('\n').split('\n')
    start = lines.index('En conséquence, Nous, Peuple tchadien :')
    dashes = [i for i in range(start + 1, len(lines)) if lines[i].startswith('- ')]
    if len(dashes) != 9 or lines[dashes[5]].count(PREAMBLE_OLD_6) != 1:
        sys.exit('preambule.md: the list is not the one the law amends')
    lines[dashes[5]] = lines[dashes[5]].replace(PREAMBLE_OLD_6, PREAMBLE_NEW_6)
    for pos, text in PREAMBLE_INSERT:
        lines.insert(start + pos, text)
    out['preambule.md'] = '\n'.join(lines) + '\n'
    return out


def law_segments(pdf):
    if not shutil.which('pdftotext'):
        sys.exit('pdftotext not found: install poppler, or run with --offline to skip the gate')
    s = subprocess.run(['pdftotext', '-enc', 'UTF-8', '-layout', str(pdf), '-'], capture_output=True,
                       check=True).stdout.decode('utf-8')
    s = s[s.index('Loi constitutionnelle N°001/PC/2025 Portant'):s.index('DECISION ')]
    s = re.sub(r'(?m)^\s*SECRETARIAT GENERAL DU GOUVERNEMENT\s*$', '', s)
    s = re.sub(r'(?m)^\s*\d+\s+JOURNAL OFFICIEL DE LA REPUBLIQUE DU TCHAD\s+OCTOBRE 2025\s*$', '', s)
    parts = re.split(r'(?m)^\s*(?=Article \d+\s*\((?:ancien|nouveau)\)|\((?:AU LIEU DE|LIRE|Au lieu de)\)|TITRE XVI'
                     r'|Le reste sans changement|Article 2 : la présente)', s)
    seg = {'ancien': {}, 'nouveau': {}}
    for p in parts:
        m = re.match(r'Article (\d+)\s*\((ancien|nouveau)\)\s*:?\s*', p)
        if m:
            body = p[m.end():]
            # Law Art. 290 (ancien) runs into Art. 291 (ancien) on the page.
            for k, b in zip([int(m.group(1))] + [int(x) for x in re.findall(r'Article (\d+)\s*\n?\s*\(ancien\)', body)],
                            re.split(r'Article \d+\s*\n?\s*\(ancien\)\s*:?', body)):
                seg[m.group(2)][k] = norm(b)  # a later copy (the JO repeats a fragment of Art. 233-234) wins
    return seg, s


def gate(pdf, base, new):
    data = pdf.read_bytes()
    h = hashlib.sha256(data).hexdigest()
    if h != SOURCE_SHA256:
        sys.exit(f'source sha256 {h} != {SOURCE_SHA256}')
    seg, whole = law_segments(pdf)
    fixes = {}
    for n, bad, good in FIXES:
        fixes.setdefault(n, []).append((norm(bad), norm(good)))
    arts = {f: norm(t.split('\n', 1)[1]) for f, t in base.items() if f.startswith('art-')}
    ok = total = 0
    for op in OPS:
        law_n, f, kind, paras = op[:4]
        if law_n is None or kind == 'remove':
            continue
        total += 1
        src = seg['nouveau'][law_n]
        for bad, good in fixes.get(law_n, []):
            if bad[1:] not in src:
                sys.exit(f'law Art. {law_n}: fix {bad!r} not in the source')
            src = src.replace(bad[1:], good[1:])
        mine = norm(' '.join(paras))
        if mine == src:
            ok += 1
        else:
            print(f'law Art. {law_n} -> {f}: MISMATCH\n  source: {src}\n  here:   {mine}')
    # The mapping: each law article's old wording is closest to the file it is mapped to.
    mapped = 0
    for op in OPS:
        law_n, f = op[0], op[1]
        if law_n is None or law_n not in seg['ancien'] or seg['ancien'][law_n] == 'supprimé.':
            continue
        a = seg['ancien'][law_n]
        if op[2] == 'para':
            best, r = f, difflib.SequenceMatcher(None, a, norm(op[4])).ratio()
        else:
            best = max(arts, key=lambda k: difflib.SequenceMatcher(None, a, arts[k]).ratio())
            r = difflib.SequenceMatcher(None, a, arts[best]).ratio()
        if best != f:
            sys.exit(f'law Art. {law_n} (ancien) matches {best} best, not {f}')
        mapped += 1
        if r < 0.97:
            print(f'  note: law Art. {law_n} (ancien) ~ {f}: similarity {r:.3f} (wording of this edition differs)')
    # Law Art. 196 is deleted without its text: the offset of its neighbours (law n = file n-1 from Art. 160 to 235).
    if not all(int(op[1][4:7]) == op[0] + 1 for op in OPS if op[0] and 160 <= op[0] <= 235):
        sys.exit('law Art. 160-235 are not uniformly Art. 161-236 here')
    pre = norm(new['preambule.md'])
    for _, text in PREAMBLE_INSERT:
        q = norm(text[2:-2])
        if q not in whole.replace('\n', ' ') and q not in norm(whole):
            sys.exit(f'preamble formulation not in the source: {q[:60]}')
        if q not in pre:
            sys.exit('preamble formulation not written')
    if 'TITRE XVI (nouveau) : DE LA MEDIATURE DE LA REPUBLIQUE' not in norm(whole):
        sys.exit('title XVI not in the source')
    if 'suppression du mot « corruption »' not in norm(whole):
        sys.exit('preamble deletion not in the source')
    print(f'gate: source sha256 ok; new texts {ok}/{total} match the JO; old wording maps {mapped}/{mapped} files; '
          f'preamble 3/3')
    return ok == total


def readme(base_readme, base, new):
    changed = {f for f, t in new.items() if t is not None}
    removed = {f for f, t in new.items() if t is None}
    out = []
    for line in base_readme.rstrip('\n').split('\n'):
        m = re.match(r'\| (.+?) \| \[(.+?)\]\(.+?\) \| (\d+) \| (.*?) \|$', line)
        if line.startswith('Const. · '):
            line = re.sub(r'1 versions, from 2023-12-29 \(latest in force: 2023-12-29\)',
                          f'2 versions, from 2023-12-29 (latest in force: {IN_FORCE})', line)
        elif m and m.group(2) in removed:
            line = f'| {m.group(1)} | abrogé ({LAW_SHORT}) | {int(m.group(3)) + 1} | {IN_FORCE} |'
        elif m and m.group(2) in changed:
            line = f'| {m.group(1)} | [{m.group(2)}]({m.group(2)}) | {int(m.group(3)) + 1} | {IN_FORCE} |'
        out.append(line)
    rows = '\n'.join(f'| {op[0] if op[0] else ""} | {art_label(op[1])} |' for op in OPS if op[0])
    return '\n'.join(out) + f'''

## Versions

- 2023-12-29: the Constitution as adopted by the referendum of 17 December 2023 and promulgated on 29 December 2023,
  in the Présidence's edition of June 2024 (<{BASE_URL}>).
- {IN_FORCE}: {LAW} {LAW_TITLE}, adopted by Parliament in congress on 3 October 2025, declared in conformity by
  décision n° 007/CC/2025 of 7 October 2025, promulgated by décret n° 2558/PR/2025, signed on 8 October 2025
  (<{PROMULGATION_URL}>). In force from its promulgation (art. 2).
  Official text: Journal officiel de la République du Tchad, 66e année, n° 10, octobre 2025, numéro spécial. The
  Journal officiel's own site was unreachable; the copy used is the JO pages hosted by droit-et-politique-en-afrique.info:
  <{SOURCE_URL}>
  (retrieved {RETRIEVED}, sha256 `{SOURCE_SHA256}`). The Présidence and the Sénat publish only the 2023 text.

Made by `tools/constitution/append.py`, which checks every new text against the JO pages.

## How the 2025 law maps to these files

The law quotes each article's old and new text and numbers the articles as the official text of 2023 does (and as the
Conseil constitutionnel's decision does). This edition numbers them the same up to Art. 158, then differently: law Art.
160-235 are Art. 161-236 here, and law Art. 284-291 are Art. 283-290 here. Each change was placed by the old wording
the law quotes. Law Art. 196, deleted without its text being quoted, is Art. 197 here (by that offset: members of the
Government answerable before the ordinary courts outside high treason).

| Law article | Here |
| ---: | --- |
{rows}

- Préambule: "corruption" taken out of the 6th dash of the list "Nous, Peuple tchadien" (with its article and comma),
  and the two formulations set as its 7th and 9th dashes, as the law says, each ending " ;" like the other dashes.
- Art. 159 here also holds the Council's composition and "Le Ministre de la justice en est de droit le premier
  vice-président", which the law's old Art. 159 does not quote: only the quoted sentence is replaced.
- Art. 283-285 here hold the law's new Art. 284-286. Art. 286 and 288-290 here (law Art. 287, 289-291) are repealed.
  Art. 287 here (law Art. 288) is not named by the law and stays.
- Wording as printed in the JO, including "hampe La devise" (Art. 8, no full stop), "pour pouvoir ce poste" (Art. 120)
  and "trente et-un" (Art. 187). Two transcription marks are corrected: "'près" (Art. 159) and "('Assemblée" (Art. 180).
  The first letter of each article is a capital, as in the rest of this text.
'''


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--repo', required=True)
    ap.add_argument('--pdf', help='the JO pages (default: download)')
    ap.add_argument('--offline', action='store_true', help='skip the gate (no download, no pdftotext)')
    ap.add_argument('--date', help='committer date, ISO 8601 (default now)')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()
    repo = Path(a.repo)
    head = git(repo, 'rev-parse', 'HEAD').decode().strip()
    if head != git(repo, 'rev-parse', 'refs/remotes/origin/main').decode().strip():
        sys.exit('HEAD is not origin/main: fetch and check out main first')
    names = [n for n in git(repo, 'ls-tree', '--name-only', head, D).decode().split('\n') if n]
    base = {n[len(D):]: git(repo, 'show', f'{head}:{n}').decode('utf-8') for n in names}
    new = apply(base)
    if not a.offline:
        pdf = Path(a.pdf) if a.pdf else None
        if pdf is None:
            pdf = Path(tempfile.mkdtemp()) / 'jo.pdf'
            req = urllib.request.Request(SOURCE_URL, headers={'User-Agent': 'Mozilla/5.0'})
            pdf.write_bytes(urllib.request.urlopen(req, timeout=120).read())
        if not gate(pdf, base, new):
            sys.exit('gate failed')
    removed = sorted(f for f, t in new.items() if t is None)
    changed = sorted(f for f, t in new.items() if t is not None)
    order = lambda f: (0, int(f[4:7])) if f.startswith('art-') else ((-1, 0) if f == 'preambule.md' else (1, int(f[6:9])))
    labels = lambda fs: ', '.join(art_label(f) for f in sorted(fs, key=order))
    provisions = len(base) - 1 - len(removed)  # README.md is not a provision
    print(f'changed {len(changed)}, removed {len(removed)}, provisions after: {provisions}')
    if a.dry_run:
        return
    pdate = git(repo, 'log', '-1', '--format=%cI', head).decode().strip()
    cdate = dt.datetime.fromisoformat(a.date) if a.date else dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    if cdate < dt.datetime.fromisoformat(pdate):
        sys.exit(f'committer date {cdate} is before origin/main ({pdate})')

    def commit(parent, files, author, adate, cd, msg):
        idx = Path(tempfile.mkdtemp()) / 'index'
        env = dict(os.environ, GIT_INDEX_FILE=str(idx))
        git(repo, 'read-tree', parent, env=env)
        for path, text in files.items():
            if text is None:
                git(repo, 'update-index', '--force-remove', path, env=env)
            else:
                blob = git(repo, 'hash-object', '-w', '--no-filters', '--stdin', input=text.encode('utf-8')).decode().strip()
                git(repo, 'update-index', '--add', '--cacheinfo', f'100644,{blob},{path}', env=env)
        tree = git(repo, 'write-tree', env=env).decode().strip()
        cenv = dict(os.environ, GIT_AUTHOR_NAME=author[0], GIT_AUTHOR_EMAIL=author[1], GIT_AUTHOR_DATE=adate,
                    GIT_COMMITTER_NAME=COMMITTER[0], GIT_COMMITTER_EMAIL=COMMITTER[1], GIT_COMMITTER_DATE=cd)
        return git(repo, '-c', f'user.name={COMMITTER[0]}', '-c', f'user.email={COMMITTER[1]}', 'commit-tree', tree,
                   '-p', parent, input=msg.encode('utf-8'), env=cenv).decode().strip()

    def wrap(text, width=100):
        out, line = [], ''
        for w in text.split():
            if line and len(line) + 1 + len(w) > width:
                out.append(line)
                line = w
            else:
                line = f'{line} {w}' if line else w
        return out + ([line] if line else [])

    body = [
        f'Const.: {len(changed) + len(removed)} provisions ({LAW_SHORT})', '',
        *wrap(f'{LAW} {LAW_TITLE}, promulgated by décret n° 2558/PR/2025 (Journal officiel de la République du Tchad, '
              f'66e année, n° 10, octobre 2025, numéro spécial). Adopted by Parliament in congress on {ENACTED}, in '
              f'force from its promulgation on {IN_FORCE} (art. 2).'), '',
        *wrap(f'Const., changed: {labels(changed)}'),
        *wrap(f'Const., removed: {labels(removed)}'), '',
        *wrap('The law numbers the articles as the official text of 2023 does; this edition (Présidence, June 2024) '
              'numbers them the same up to Art. 158, then law Art. 160-235 = Art. 161-236 here and law Art. 284-291 = '
              'Art. 283-290 here. Each change is placed by the old wording the law quotes; law Art. 196, deleted '
              'without its text, is Art. 197 here. Art. 159 here: only the sentence the law quotes is replaced. See '
              'constitution/README.md.'), '',
        *wrap('Official text from the Journal officiel de la République du Tchad (the pages as hosted by '
              'droit-et-politique-en-afrique.info; the Journal officiel\'s own site was unreachable).'), '',
        f'Law: {LAW}',
        'Kind: constitution',
        f'Enacted: {ENACTED}',
        f'In-force: {IN_FORCE}',
        f'In-force-basis: art. 2 (in force from promulgation); décret n° 2558/PR/2025 signed {IN_FORCE}, {PROMULGATION_URL}',
        f'Source: {SOURCE_URL}',
        'Source-status: official text (Journal officiel de la République du Tchad, 66e année, n° 10, octobre 2025)',
        f'Source-sha256: {SOURCE_SHA256}',
        'Words-changed: yes',
        f'Affecting: Const. {labels(changed + removed)}',
        'Act: Const.',
        f'Provisions: {provisions}',
    ]
    files1 = {D + f: t for f, t in new.items()}
    c1 = commit(head, files1, (LAW, LAW_EMAIL), AUTHOR_DATE, cdate.isoformat(), '\n'.join(body) + '\n')
    files2 = {D + 'README.md': readme(base['README.md'], base, new),
              'tools/constitution/append.py': Path(__file__).read_text(encoding='utf-8')}
    cd2 = (cdate + dt.timedelta(seconds=1)).isoformat()
    msg2 = ('constitution/README.md: the 2025 revision (versions, source, how the law maps to the files); '
            'tools/constitution/append.py\n\nKind: documentation\n')
    c2 = commit(c1, files2, COMMITTER, cd2, cd2, msg2)
    git(repo, 'reset', '-q', '--keep', c2)
    print(f'{c1} revision\n{c2} documentation\nnot pushed')


if __name__ == '__main__':
    main()
