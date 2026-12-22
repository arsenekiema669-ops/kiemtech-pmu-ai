#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
KIEMTECH PMU IA — prédiction de l'arrivée du Quinté+ PMU.

Le programme récupère la course Quinté+ du jour (ou d'une date / d'une course
donnée), lit les cotes Simple Gagnant du marché, en déduit la probabilité de
victoire de chaque cheval, puis estime les chances de top 3 et de top 5 ainsi
que l'arrivée la plus probable.

Sources :
  - partants et conditions : API publique PMU (online.turfinfo.api.pmu.fr)
  - cotes Simple Gagnant  : page course ZEturf (cotes de référence / live)

Aucune dépendance externe : Python 3.8+ et la bibliothèque standard.

Exemples :
  python3 kiemtech_pmu_ia.py                      # Quinté+ du jour
  python3 kiemtech_pmu_ia.py --date 2026-12-22    # une autre date
  python3 kiemtech_pmu_ia.py --course R1C3        # une autre course du jour
  python3 kiemtech_pmu_ia.py --html sortie.html   # + page HTML à partager
  python3 kiemtech_pmu_ia.py --json               # sortie machine

Rappel : ce sont des probabilités estimées à partir du marché, pas des
certitudes. Le Quinté+ reste un jeu de hasard.
"""

import argparse
import datetime as dt
import itertools
import json
import random
import re
import sys
import unicodedata
import urllib.error
import urllib.request

PMU_API = "https://online.turfinfo.api.pmu.fr/rest/client/61/programme/{date}"
ZETURF = "https://www.zeturf.fr/fr/course-du-jour/{date}/{slug}"
ZETURF_REUNION = "https://www.zeturf.fr/fr/reunion-du-jour/{date}/R{num}-{slug}"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
TIMEOUT = 30


# --------------------------------------------------------------------------
# outils réseau / texte
# --------------------------------------------------------------------------
def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read().decode("utf-8", "replace")


def http_json(url):
    return json.loads(http_get(url))


def slugify(s):
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower()
    s = re.sub(r"[’'`]", "-", s)
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return re.sub(r"-{2,}", "-", s).strip("-")


def fr(n, dec=1):
    return ("%.*f" % (dec, n)).replace(".", ",")


def title_name(s):
    """IN LOVE REGLISSE -> In Love Reglisse ; IMAGE D'ATALANTE -> Image d'Atalante ;
    MONT SAINT-MICHEL -> Mont Saint-Michel."""
    small = {"de", "du", "des", "la", "le", "les", "et", "d", "l"}
    words = []
    for i, w in enumerate(s.split()):
        lw = w.lower()
        if i > 0 and lw in small:
            words.append(lw)
            continue
        if "'" in w:
            pre, _, post = w.partition("'")
            pre = pre.lower() if pre.lower() in {"d", "l", "qu"} else pre.capitalize()
            words.append(pre + "'" + "-".join(x.capitalize() for x in post.split("-")))
        else:
            words.append("-".join(x.capitalize() for x in w.split("-")))
    return " ".join(words)


def title_driver(s):
    """R.DUBORD -> R. Dubord ; P.PH. PLOQUIN -> P.Ph. Ploquin ; SMR .ALKIRAYW -> Smr. Alkirayw."""
    s = re.sub(r"\s*\.\s*", ".", s.strip())
    s = re.sub(r"\s+", " ", s)
    out = []
    for tok in s.split(" "):
        if not tok:
            continue
        parts = [x for x in tok.split(".") if x]
        if len(parts) >= 2:
            initials = ".".join(x.capitalize() if len(x) > 1 else x.upper() for x in parts[:-1]) + "."
            out.append(initials + " " + parts[-1].capitalize())
        elif len(parts) == 1 and tok.endswith("."):
            out.append(parts[0].capitalize() + ".")
        else:
            out.append(tok.capitalize())
    return " ".join(out)


# --------------------------------------------------------------------------
# données PMU
# --------------------------------------------------------------------------
def find_race(date, course=None):
    """Renvoie (reunion, course_dict) de la course visée (Quinté+ par défaut)."""
    prog = http_json(PMU_API.format(date=date.strftime("%d%m%Y")))
    reunions = prog["programme"]["reunions"]
    if course:
        m = re.match(r"R(\d+)C(\d+)$", course.strip().upper())
        if not m:
            raise SystemExit("Format de course invalide : attendu R1C1, R3C4, ...")
        rnum, cnum = int(m.group(1)), int(m.group(2))
        for r in reunions:
            if r["numOfficiel"] == rnum:
                for c in r["courses"]:
                    if c["numOrdre"] == cnum:
                        return r, c
        raise SystemExit("Course %s introuvable le %s." % (course, date))
    for r in reunions:
        for c in r["courses"]:
            if "QUINTE_PLUS" in [p["typePari"] for p in c.get("paris", [])]:
                return r, c
    raise SystemExit("Aucun Quinté+ trouvé le %s (pas de réunion PMU ce jour-là ?)." % date)


def participants(date, rnum, cnum):
    url = PMU_API.format(date=date.strftime("%d%m%Y")) + "/R%d/C%d/participants" % (rnum, cnum)
    data = http_json(url)
    out = {}
    for p in data.get("participants", []):
        if p.get("statut") and p["statut"] != "PARTANT":
            continue
        out[p["numPmu"]] = {
            "num": p["numPmu"],
            "nom": title_name(p.get("nom", "")),
            "driver": title_driver(p.get("driver", "") or ""),
            "entraineur": p.get("entraineur", "") or "",
            "age": p.get("age"),
            "sexe": p.get("sexe", ""),
            "musique": p.get("musique", ""),
            "courses": p.get("nombreCourses"),
            "victoires": p.get("nombreVictoires"),
            "gains": (p.get("gainsParticipant") or {}).get("gainsCarriere"),
        }
    return out


# --------------------------------------------------------------------------
# cotes ZEturf
# --------------------------------------------------------------------------
def zeturf_urls(date, reunion, course):
    d = date.strftime("%Y-%m-%d")
    hip = slugify(reunion["hippodrome"]["libelleLong"].replace("HIPPODROME DE ", "").replace("HIPPODROME D'", ""))
    rnum, cnum = reunion["numOfficiel"], course["numOrdre"]
    cands = [
        ZETURF.format(date=d, slug="R%dC%d-%s-%s" % (rnum, cnum, hip, slugify(course["libelle"]))),
        ZETURF.format(date=d, slug="R%dC%d-%s" % (rnum, cnum, hip)),
    ]
    union = ZETURF_REUNION.format(date=d, num=rnum, slug=hip)
    return cands, union


def zeturf_odds(date, reunion, course):
    """Cotes Simple Gagnant par numéro de cheval. {num: cote décimale}."""
    cands, union = zeturf_urls(date, reunion, course)
    page = None
    for url in cands:
        try:
            page = http_get(url)
            if "cotesInfos" in page:
                break
            page = None
        except urllib.error.HTTPError:
            page = None
        except Exception:
            page = None
    if page is None:
        # dernier recours : retrouver le lien exact de la course sur la page réunion
        try:
            listing = http_get(union)
            rnum, cnum = reunion["numOfficiel"], course["numOrdre"]
            m = re.search(r"/fr/course-du-jour/%s/R%dC%d-[^\"?]+" % (date.strftime("%Y-%m-%d"), rnum, cnum), listing)
            if m:
                page = http_get("https://www.zeturf.fr" + m.group(0))
        except Exception:
            page = None
    if not page or "cotesInfos" not in page:
        return {}
    i = page.find("cotesInfos: ")
    j = page.find("\n", i)
    raw = page[i + len("cotesInfos: "):j].strip().rstrip(",")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    odds = {}
    for k, v in data.items():
        if not k.isdigit():
            continue
        o = (v.get("odds") or {}).get("SG") or (v.get("odds") or {}).get("reference")
        if isinstance(o, (int, float)) and o > 1:
            odds[int(k)] = float(o)
    return odds


# --------------------------------------------------------------------------
# modèle
# --------------------------------------------------------------------------
def harville(order, weights):
    """P(ordre exact) sous le modèle de Harville."""
    p, ws = 1.0, dict(weights)
    for n in order:
        tot = sum(ws.values())
        if n not in ws or tot <= 0:
            return 0.0
        p *= ws[n] / tot
        del ws[n]
    return p


def sample_inclusion(weights, draws=120000, seed=7):
    """Simulation du modèle de Harville.

    Renvoie (inclusion, couples_gagnants, couples_places, trios) :
      inclusion      : {num: (p_top3, p_top5)}
      couples_gagnants : {(a, b): p} — les deux premiers, ordre indifférent
      couples_places   : {(a, b): p} — les deux dans les trois premiers
      trios            : {(a, b, c): p} — les trois premiers, ordre indifférent
    """
    rnd = random.Random(seed)
    nums = list(weights)
    w = [weights[n] for n in nums]
    c3 = {n: 0 for n in nums}
    c5 = {n: 0 for n in nums}
    paire_g = {}
    paire_p = {}
    trio = {}
    for _ in range(draws):
        pool, ww = nums[:], w[:]
        podium = []
        for k in range(5):
            r = rnd.random() * sum(ww)
            acc = 0.0
            chosen = pool[-1]
            for idx, x in enumerate(ww):
                acc += x
                if r <= acc:
                    chosen = pool[idx]
                    pool.pop(idx)
                    ww.pop(idx)
                    break
            if k < 3:
                c3[chosen] += 1
                podium.append(chosen)
            c5[chosen] += 1
        if len(podium) == 3:
            g = tuple(sorted(podium[:2]))
            paire_g[g] = paire_g.get(g, 0) + 1
            for i in range(3):
                for j in range(i + 1, 3):
                    key = tuple(sorted((podium[i], podium[j])))
                    paire_p[key] = paire_p.get(key, 0) + 1
            t = tuple(sorted(podium))
            trio[t] = trio.get(t, 0) + 1
    return (
        {n: (c3[n] / draws, c5[n] / draws) for n in nums},
        {k: v / draws for k, v in paire_g.items()},
        {k: v / draws for k, v in paire_p.items()},
        {k: v / draws for k, v in trio.items()},
    )


def top_combos(dico, n=3):
    """Les n combinaisons les plus probables, triées."""
    return [{"combinaison": list(k), "p": v} for k, v in sorted(dico.items(), key=lambda x: -x[1])[:n]]


def analyse_race(date, reunion, course, draws=120000):
    """Analyse complète d'une course : partants, cotes, probabilités."""
    rnum, cnum = reunion["numOfficiel"], course["numOrdre"]
    parts = participants(date, rnum, cnum)
    odds = zeturf_odds(date, reunion, course)

    nums = [n for n in odds if n in parts]
    if len(nums) < 5:
        return None

    raw = {n: 1.0 / odds[n] for n in nums}
    total = sum(raw.values())
    w = {n: x / total for n, x in raw.items()}
    margin = (total - 1.0) * 100.0

    rank = sorted(nums, key=lambda n: (-w[n], n))
    inc, couples_g, couples_p, trios = sample_inclusion(w, draws=draws)
    top5 = rank[:5]

    return {
        "numero": "R%dC%d" % (rnum, cnum),
        "quinte": "QUINTE_PLUS" in [x["typePari"] for x in course.get("paris", [])],
        "date": date.isoformat(),
        "reunion": {
            "num": rnum,
            "hippodrome": reunion["hippodrome"]["libelleLong"],
            "pays": (reunion.get("pays") or {}).get("libelle", ""),
        },
        "course": {
            "num": cnum,
            "nom": title_name(course["libelle"]),
            "heure_utc": dt.datetime.fromtimestamp(course["heureDepart"] / 1000, dt.timezone.utc).strftime("%H:%M"),
            "distance": course.get("distance"),
            "partants": course.get("nombreDeclaresPartants"),
        },
        "marge": margin,
        "chevaux": [
            {
                "num": n,
                "nom": parts[n]["nom"],
                "driver": parts[n]["driver"],
                "cote": odds[n],
                "p_victoire": w[n],
                "p_top3": inc[n][0],
                "p_top5": inc[n][1],
            }
            for n in rank
        ],
        "arrivee": top5,
        "p_arrivee_exacte": harville(top5, w),
        "p_podium_exact": harville(top5[:3], w),
        "p_podium_ensemble": sum(harville(x, w) for x in itertools.permutations(top5[:3], 3)),
        "p_top5_ensemble": sum(harville(x, w) for x in itertools.permutations(top5, 5)),
        "couples_gagnants": top_combos(couples_g),
        "couples_places": top_combos(couples_p),
        "trios": top_combos(trios),
    }


def predict(date, course=None, draws=120000):
    reunion, c = find_race(date, course)
    res = analyse_race(date, reunion, c, draws=draws)
    if res is None:
        raise SystemExit(
            "Cotes indisponibles pour cette course (ZEturf ne la couvre pas encore).\n"
            "Réessayez plus tard : les cotes sont publiées la veille au soir."
        )
    return res


def day_races(date, max_reunion=5):
    """Toutes les courses du jour à analyser (réunions 1 à max_reunion)."""
    prog = http_json(PMU_API.format(date=date.strftime("%d%m%Y")))
    out = []
    for r in prog["programme"]["reunions"]:
        if r["numOfficiel"] > max_reunion:
            continue
        for c in r["courses"]:
            if c.get("nombreDeclaresPartants", 0) < 5:
                continue
            out.append((r, c))
    return out


def build_app(date, path, max_reunion=5, draws=25000, workers=6):
    """Construit l'application HTML du jour (toutes les courses, sans réseau)."""
    from concurrent.futures import ThreadPoolExecutor

    races = day_races(date, max_reunion=max_reunion)

    def one(item):
        r, c = item
        try:
            return analyse_race(date, r, c, draws=draws)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = [x for x in ex.map(one, races) if x]
    results.sort(key=lambda x: (x["reunion"]["num"], x["course"]["num"]))
    with open(path, "w", encoding="utf-8") as f:
        f.write(render_app(results, date))
    return len(results), len(races)


# --------------------------------------------------------------------------
# sorties
# --------------------------------------------------------------------------
def render_text(res):
    c, r = res["course"], res["reunion"]
    heure = res["course"]["heure_utc"]
    hh, mm = heure.split(":")
    heure_paris = "%02d:%s" % ((int(hh) + 1) % 24, mm)
    d = dt.date.fromisoformat(res["date"])

    lines = []
    lines.append("KIEMTECH PMU IA — arrivée probable du %s" % d.strftime("%d/%m/%Y"))
    lines.append(
        "%s · %s (R%dC%d) · %s heure de Paris (%s GMT) · %s mètres"
        % (c["nom"], r["hippodrome"].replace("HIPPODROME DE ", "").title(), r["num"], c["num"], heure_paris, heure, c["distance"])
    )
    lines.append("")
    lines.append("ARRIVÉE PROBABLE : " + " - ".join(str(n) for n in res["arrivee"]))
    lines.append("")
    lines.append("Chances par cheval (victoire / top 3 / top 5) :")
    for h in res["chevaux"]:
        lines.append(
            "  %2d %-22s %-16s cote %5s   %4s %%  %4s %%  %4s %%"
            % (
                h["num"],
                h["nom"][:22],
                h["driver"][:16],
                fr(h["cote"]),
                fr(h["p_victoire"] * 100),
                fr(h["p_top3"] * 100),
                fr(h["p_top5"] * 100),
            )
        )
    lines.append("")
    lines.append(
        "Arrivée exacte %s → %s %% ; podium exact %s → %s %%"
        % (
            " - ".join(str(n) for n in res["arrivee"]),
            fr(res["p_arrivee_exacte"] * 100, 2),
            " - ".join(str(n) for n in res["arrivee"][:3]),
            fr(res["p_podium_exact"] * 100, 1),
        )
    )
    lines.append(
        "Les 3 favoris sur le podium, ordre indifférent → %s %% ; les 5 mêmes chevaux en désordre → %s %%"
        % (fr(res["p_podium_ensemble"] * 100, 1), fr(res["p_top5_ensemble"] * 100, 1))
    )
    def fmt_combos(items):
        return " · ".join(
            "%s (%s %%)" % ("-".join(str(x) for x in it["combinaison"]), fr(it["p"] * 100, 1))
            for it in items
        )

    lines.append("Jeux les plus probables :")
    lines.append("  Couplé gagnant : " + fmt_combos(res["couples_gagnants"]))
    lines.append("  Couplé placé   : " + fmt_combos(res["couples_places"]))
    lines.append("  Trio           : " + fmt_combos(res["trios"]))

    bases = [h["num"] for h in res["chevaux"] if h["p_top5"] >= 0.5]
    if bases:
        lines.append("Bases (plus d'une chance sur deux d'être dans les 5) : " + ", ".join(str(n) for n in bases))
    lines.append("")
    lines.append(
        "Méthode : cotes Simple Gagnant du marché (marge %.0f %% retirée), modèle de Harville pour le top 5. "
        "Estimations, pas des certitudes — jeu réservé aux adultes." % res["marge"]
    )
    return "\n".join(lines)


def render_html(res):
    c, r = res["course"], res["reunion"]
    hh, mm = c["heure_utc"].split(":")
    heure_paris = "%02d:%s" % ((int(hh) + 1) % 24, mm)
    d = dt.date.fromisoformat(res["date"])
    rows = []
    for i, h in enumerate(res["chevaux"], 1):
        rows.append(
            "<tr%s><td class=n>%d</td><td><b>%s</b><small>%s</small></td><td class=c>%s</td>"
            "<td class=p>%s %%<div class=bar><span style='width:%.1f%%'></span></div></td>"
            "<td class=p>%s %%<div class=bar><span style='width:%.1f%%;background:#6b8f71'></span></div></td>"
            "<td class=p>%s %%<div class=bar><span style='width:%.1f%%;background:#9bb3a0'></span></div></td></tr>"
            % (
                " class=top" if i <= 3 else "",
                h["num"], h["nom"], h["driver"],
                fr(h["cote"]),
                fr(h["p_victoire"] * 100), h["p_victoire"] * 100,
                fr(h["p_top3"] * 100), h["p_top3"] * 100,
                fr(h["p_top5"] * 100), h["p_top5"] * 100,
            )
        )
    return """<!DOCTYPE html><html lang=fr><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>KIEMTECH PMU IA — %(date)s</title>
<style>
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;background:#f6f8f6;color:#15251b;line-height:1.45}
header{background:#123524;color:#f3f7f2;padding:24px 16px}
.w{max-width:820px;margin:0 auto}
.k{font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:#a9c8b3;margin:0 0 6px}
h1{font-size:24px;margin:0 0 6px}.s{font-size:14px;color:#cfe0d4;margin:0}
main{max-width:820px;margin:0 auto;padding:0 16px 40px}
.arr{background:#fff;border:1px solid #dde5df;border-radius:10px;padding:16px;margin:18px 0;text-align:center}
.arr b{display:block;font-size:13px;letter-spacing:.06em;text-transform:uppercase;color:#5b6b61;margin-bottom:6px}
.arr span{font-size:28px;font-weight:700;letter-spacing:.04em;color:#1f6f4a}
table{width:100%%;border-collapse:collapse;background:#fff;border:1px solid #dde5df;border-radius:10px;overflow:hidden;font-size:14px}
th{background:#eef3ef;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#5b6b61;text-align:left;padding:9px 8px;border-bottom:1px solid #dde5df}
td{padding:8px;border-bottom:1px solid #dde5df;vertical-align:middle}
tr:last-child td{border:0}tr.top td{background:#f2f8f4}
td.n{width:32px;font-weight:700;text-align:center}td.c{width:58px;white-space:nowrap}
td small{display:block;color:#5b6b61;font-size:12px}
td.p{width:120px;font-size:13px;white-space:nowrap}
.bar{height:5px;background:#e6ece7;border-radius:3px;margin-top:4px;overflow:hidden}
.bar span{display:block;height:100%%;background:#1f6f4a;border-radius:3px}
.box{background:#fff;border:1px solid #dde5df;border-radius:10px;padding:14px 16px;margin-top:16px;font-size:14px}
footer{font-size:12px;color:#5b6b61;margin-top:18px}
@media(max-width:640px){td.p{width:86px}td.c{width:44px}h1{font-size:20px}.arr span{font-size:24px}}
</style></head><body>
<header><div class=w><p class=k>KIEMTECH PMU IA</p><h1>Arrivée probable — %(date)s</h1>
<p class=s>%(nom)s · %(hip)s (R%(rn)dC%(cn)d) · %(hp)s heure de Paris (%(hu)s GMT) · %(dist)s m</p></div></header>
<main>
<div class=arr><b>Arrivée probable</b><span>%(arr)s</span></div>
<table><thead><tr><th>N°</th><th>Cheval / driver</th><th>Cote</th><th>Victoire</th><th>Top 3</th><th>Top 5</th></tr></thead>
<tbody>%(rows)s</tbody></table>
<div class=box>Ordre exact : %(pe)s %% · les 3 favoris sur le podium (ordre indifférent) : %(pp)s %% · les 5 mêmes chevaux en désordre : %(p5)s %%</div>
<div class=box><b>Jeux les plus probables</b><br>%(jeux)s</div>
<div class=box><b>Méthode.</b> Cotes Simple Gagnant du marché, marge de %(marge)s %% retirée ; modèle de Harville pour le top 3 et le top 5. Ce sont des estimations, pas des certitudes : le Quinté+ reste un jeu de hasard.</div>
<footer>KIEMTECH PMU IA · calcul du %(gen)s</footer>
</main></body></html>""" % dict(
        date=d.strftime("%d/%m/%Y"),
        nom=c["nom"], hip=r["hippodrome"].replace("HIPPODROME DE ", "").title(),
        rn=r["num"], cn=c["num"], hp=heure_paris, hu=c["heure_utc"],
        dist=c["distance"], arr=" - ".join(str(n) for n in res["arrivee"]),
        rows="".join(rows),
        pe=fr(res["p_arrivee_exacte"] * 100, 2),
        pp=fr(res["p_podium_ensemble"] * 100, 1),
        jeux="<br>".join(
            "%s : %s" % (lab, " · ".join("%s (%s %%)" % ("-".join(str(x) for x in it["combinaison"]), fr(it["p"] * 100, 1)) for it in res[key]))
            for lab, key in (("Couplé gagnant", "couples_gagnants"), ("Couplé placé", "couples_places"), ("Trio", "trios"))
        ),
        p5=fr(res["p_top5_ensemble"] * 100, 1),
        marge=fr(res["marge"], 0),
        gen=dt.datetime.now(dt.timezone.utc).strftime("%d/%m/%Y %H:%M UTC"),
    )



def build_day_json(date, path, max_reunion=5, draws=25000, workers=6):
    """Écrit les données du jour en JSON (pour l'application web)."""
    from concurrent.futures import ThreadPoolExecutor

    races = day_races(date, max_reunion=max_reunion)

    def one(item):
        r, c = item
        try:
            return analyse_race(date, r, c, draws=draws)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = [x for x in ex.map(one, races) if x]
    results.sort(key=lambda x: (x["reunion"]["num"], x["course"]["num"]))
    payload = {
        "date": date.isoformat(),
        "genere_le": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "courses": results,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    return len(results), len(races)


def render_app(results, date):
    """Application HTML autonome : une course par bloc, sans JavaScript."""
    d = date.strftime("%d/%m/%Y")
    nav, sections = [], []
    for r in results:
        c, re_ = r["course"], r["reunion"]
        hh, mm = c["heure_utc"].split(":")
        hp = "%02d:%s" % ((int(hh) + 1) % 24, mm)
        label = "%s · %s" % (r["numero"], c["nom"])
        nav.append('<a href="#%s">%s<small>%s</small></a>' % (r["numero"], label, hp))
        top = "".join(
            '<div class="top3"><span class="tn">%d</span><b>%s</b><small>%s</small>'
            '<em>%s %%</em></div>'
            % (h["num"], h["nom"], h["driver"], fr(h["p_victoire"] * 100))
            for h in r["chevaux"][:3]
        )
        rows = "".join(
            '<tr><td class=n>%d</td><td><b>%s</b><small>%s</small></td><td class=c>%s</td>'
            '<td class=p>%s %%<i style="width:%.1f%%"></i></td>'
            '<td class=p>%s %%<i class=g style="width:%.1f%%"></i></td></tr>'
            % (h["num"], h["nom"], h["driver"], fr(h["cote"]),
               fr(h["p_victoire"] * 100), h["p_victoire"] * 100,
               fr(h["p_top5"] * 100), h["p_top5"] * 100)
            for h in r["chevaux"]
        )
        def chips(items):
            return "".join(
                '<span class="chip">%s<em>%s %%</em></span>'
                % ("-".join(str(x) for x in it["combinaison"]), fr(it["p"] * 100, 1))
                for it in items
            )

        jeux = "".join(
            '<div class="jl"><span class="jl-t">%s</span><span class="chips">%s</span></div>' % (lab, chips(r[key]))
            for lab, key in (
                ("Couplé gagnant", "couples_gagnants"),
                ("Couplé placé", "couples_places"),
                ("Trio", "trios"),
            )
        )
        sections.append("""
<section id="%(num)s" class="race">
  <h2>%(num)s · %(nom)s%(badge)s</h2>
  <p class="meta">%(hip)s · %(hp)s heure de Paris (%(hu)s GMT) · %(dist)s m · %(part)s partants</p>
  <div class="arr"><span class="lab">Arrivée probable</span><span class="val">%(arr)s</span></div>
  <div class="tops">%(top)s</div>
  <div class="jeux">%(jeux)s</div>
  <details><summary>Tous les partants et leurs chances</summary>
    <table><thead><tr><th>N°</th><th>Cheval / driver</th><th>Cote</th><th>Victoire</th><th>Top 5</th></tr></thead>
    <tbody>%(rows)s</tbody></table>
  </details>
  <p class="fine">Ordre exact <b>%(pe)s %%</b> · les 3 favoris sur le podium, ordre indifférent <b>%(pp)s %%</b> · les 5 mêmes chevaux en désordre <b>%(p5)s %%</b></p>
</section>""" % dict(
            num=r["numero"], nom=c["nom"],
            badge=' <span class="bq">Quinté+</span>' if r.get("quinte") else "",
            hip=re_["hippodrome"].replace("HIPPODROME DE ", "").replace("HIPPODROME D'", "").title(),
            hp=hp, hu=c["heure_utc"], dist=c["distance"], part=c["partants"],
            arr=" - ".join(str(n) for n in r["arrivee"]),
            top=top, rows=rows, jeux=jeux,
            pe=fr(r["p_arrivee_exacte"] * 100, 2),
            pp=fr(r["p_podium_ensemble"] * 100, 1),
            p5=fr(r["p_top5_ensemble"] * 100, 1)))

    return """<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="theme-color" content="#123524">
<link rel="icon" href="icon.svg" type="image/svg+xml">
<link rel="manifest" href="manifest.json">
<title>KIEMTECH PMU IA — courses du %(date)s</title>
<style>
:root{--ink:#15251b;--mut:#5b6b61;--line:#dde5df;--bg:#f5f7f5;--green:#1f6f4a;--dark:#123524}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Arial,sans-serif;color:var(--ink);background:var(--bg);line-height:1.45;-webkit-text-size-adjust:100%%}
header{background:var(--dark);color:#f3f7f2;padding:22px 16px 16px}
.w{max-width:880px;margin:0 auto}
.k{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#a9c8b3;margin:0 0 4px}
h1{font-size:23px;margin:0 0 4px}
.sub{font-size:13px;color:#cfe0d4;margin:0}
nav{position:sticky;top:0;z-index:5;background:#0f2a1d;border-top:1px solid #1d3d2c;overflow-x:auto;white-space:nowrap;padding:8px 10px}
nav a{display:inline-block;color:#dbe8df;text-decoration:none;font-size:12px;padding:6px 10px;margin-right:6px;border:1px solid #2a4a37;border-radius:999px;background:#163527}
nav a small{display:block;color:#8fb29b;font-size:10px}
main{max-width:880px;margin:0 auto;padding:14px 14px 40px}
.race{background:#fff;border:1px solid var(--line);border-radius:12px;padding:14px 14px 10px;margin:0 0 14px;scroll-margin-top:64px}
h2{font-size:16px;margin:0 0 2px}
.bq{display:inline-block;vertical-align:middle;margin-left:6px;background:#1f6f4a;color:#fff;font-size:10px;letter-spacing:.04em;text-transform:uppercase;padding:2px 6px;border-radius:4px}
.meta{font-size:12px;color:var(--mut);margin:0 0 10px}
.arr{text-align:center;border:1px dashed #cfe0d4;background:#f6faf7;border-radius:10px;padding:10px}
.arr .lab{display:block;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--mut)}
.arr .val{font-size:26px;font-weight:700;color:var(--green);letter-spacing:.04em}
.tops{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:10px 0}
.top3{background:#f6faf7;border:1px solid var(--line);border-radius:9px;padding:8px;font-size:12px;text-align:center}
.top3 .tn{display:inline-flex;width:24px;height:24px;border-radius:50%%;background:var(--dark);color:#fff;align-items:center;justify-content:center;font-size:12px;font-weight:700;margin-bottom:4px}
.top3 b{display:block;font-size:13px}
.top3 small{display:block;color:var(--mut);font-size:11px}
.top3 em{display:block;color:var(--green);font-style:normal;font-weight:700;margin-top:2px}
.jeux{margin:2px 0 4px}
.jl{display:flex;gap:8px;align-items:baseline;padding:6px 0;border-top:1px solid #eef2ef;flex-wrap:wrap}
.jl-t{flex:0 0 100px;color:var(--mut);font-size:10px;text-transform:uppercase;letter-spacing:.04em}
.chips{display:flex;flex-wrap:wrap;gap:4px}
.chip{background:#f2f8f4;border:1px solid var(--line);border-radius:6px;padding:2px 6px;font-size:12px;font-weight:600}
.chip em{font-style:normal;font-weight:400;color:var(--mut);margin-left:4px;font-size:11px}
details{margin-top:8px}
summary{cursor:pointer;font-size:13px;color:var(--green);padding:6px 0}
table{width:100%%;border-collapse:collapse;font-size:13px;margin-top:4px}
th{text-align:left;font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--mut);border-bottom:1px solid var(--line);padding:6px 6px}
td{padding:7px 6px;border-bottom:1px solid #eef2ef;vertical-align:middle}
tr:last-child td{border:0}
td.n{width:28px;font-weight:700;text-align:center}
td small{display:block;color:var(--mut);font-size:11px}
td.c{width:52px;white-space:nowrap}
td.p{width:104px;font-size:12px;white-space:nowrap;position:relative}
td.p i{display:block;height:4px;background:var(--green);border-radius:2px;margin-top:3px}
td.p i.g{background:#8fb29b}
.fine{font-size:11px;color:var(--mut);margin:8px 0 2px}
footer{font-size:12px;color:var(--mut);max-width:880px;margin:0 auto;padding:0 16px 40px}
@media(max-width:640px){.tops{grid-template-columns:repeat(3,1fr);gap:5px}.top3{padding:6px 4px}.top3 b{font-size:11px}.top3 small{font-size:10px}h1{font-size:20px}.arr .val{font-size:23px}.race{padding:12px 10px 8px}}
</style></head><body>
<header><div class="w">
<p class="k">KIEMTECH PMU IA</p>
<h1>Les courses du %(date)s</h1>
<p class="sub">%(n)d courses analysées · arrivée probable, cotes et chances de chaque cheval</p>
</div></header>
<nav class="w">%(nav)s</nav>
<main>%(sections)s</main>
<footer>Probabilités estimées à partir des cotes Simple Gagnant du marché, marge retirée, modèle de Harville pour le top 5. Ce sont des estimations, pas des certitudes : le Quinté+ reste un jeu de hasard. Réservé aux adultes.<br>Calcul du %(gen)s.</footer>
</body></html>""" % dict(date=d, n=len(results), nav="".join(nav), sections="".join(sections),
                         gen=dt.datetime.now(dt.timezone.utc).strftime("%d/%m/%Y %H:%M UTC"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="KIEMTECH PMU IA — arrivée probable du Quinté+")
    ap.add_argument("--date", help="date (AAAA-MM-JJ), par défaut aujourd'hui")
    ap.add_argument("--course", help="course précise (R1C1) ; par défaut le Quinté+")
    ap.add_argument("--html", help="écrit aussi une page HTML à ce chemin")
    ap.add_argument("--app", help="écrit l'application HTML du jour (toutes les courses)")
    ap.add_argument("--json", action="store_true", help="sortie JSON")
    ap.add_argument("--data", help="écrit les données du jour en JSON (races.json)")
    ap.add_argument("--draws", type=int, default=120000, help="simulations Monte-Carlo (défaut 120000)")
    a = ap.parse_args(argv)

    date = dt.date.fromisoformat(a.date) if a.date else dt.date.today()

    if a.data:
        n_ok, n_all = build_day_json(date, a.data)
        print("Données écrites : %s (%d courses sur %d)" % (a.data, n_ok, n_all))
        return 0

    if a.app:
        n_ok, n_all = build_app(date, a.app)
        print("Application écrite : %s (%d courses analysées sur %d)" % (a.app, n_ok, n_all))
        return 0

    try:
        res = predict(date, a.course, draws=a.draws)
    except SystemExit as e:
        print(e, file=sys.stderr)
        return 2

    if a.html:
        with open(a.html, "w", encoding="utf-8") as f:
            f.write(render_html(res))
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print(render_text(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
