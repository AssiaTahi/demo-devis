"""Démo : agent de devis qui n'invente jamais un prix.

Lit une demande de client (texte d'e-mail) et prépare un BROUILLON de devis.

Règles garanties par le code (pas par le modèle) :
  1. Un prix vient uniquement du catalogue (catalogue.csv). Jamais d'ailleurs.
  2. Une demande hors catalogue n'a pas de prix : elle part dans « à chiffrer par l'artisan ».
  3. Une quantité absente, ambiguë ou dans la mauvaise unité devient une question au client.
  4. Chaque ligne garde la phrase exacte du client qui la justifie. En mode Claude, une ligne
     dont la phrase n'existe pas mot pour mot dans l'e-mail est rejetée.

Deux modes :
  --mode regles  (par défaut) : hors ligne, sans clé, mots-clés du catalogue.
  --mode claude  : Claude lit l'e-mail (il faut ANTHROPIC_API_KEY). Ses réponses passent
                   par les mêmes contrôles : il ne peut proposer qu'un code du catalogue.

Usage : python devis.py exemples/demande_1.txt [--mode claude] [--sortie dossier]
"""

import argparse
import csv
import json
import os
import re
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

ICI = Path(__file__).resolve().parent
UNITES = {"m2": "m²", "ml": "ml", "u": "unité(s)", "forfait": "forfait"}
VERBES_TRAVAUX = ("changer", "installer", "remplacer", "refaire", "poser", "ajouter", "creer",
                  "mettre", "renover", "construire", "abattre", "monter", "isoler")


# ---------- outils texte ----------

def normaliser(texte):
    """Minuscules, sans accents, espaces simples (pour comparer, jamais pour afficher)."""
    t = unicodedata.normalize("NFD", texte.lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", t).strip()


def phrases(texte):
    morceaux = re.split(r"(?<=[.!?])\s+|\n+", texte)
    return [m.strip() for m in morceaux if m.strip()]


def nombre(s):
    return float(s.replace(",", "."))


# ---------- catalogue ----------

def lire_catalogue(chemin=ICI / "catalogue.csv"):
    with open(chemin, encoding="utf-8") as f:
        lignes = list(csv.DictReader(f, delimiter=";"))
    cat = {}
    for l in lignes:
        cat[l["code"]] = {
            "code": l["code"],
            "designation": l["designation"],
            "unite": l["unite"],
            "prix_ht": round(float(l["prix_ht"]), 2),
            "mots_cles": [normaliser(m) for m in l["mots_cles"].split("|") if m.strip()],
        }
    return cat


# ---------- extraction : mode règles ----------

def quantites(phrase_norm, article):
    """Quantités trouvées dans la phrase, dans l'unité de l'article."""
    u = article["unite"]
    if u == "m2":
        motif = r"(\d+(?:[.,]\d+)?)\s*(?:m2|m²|metres? carres?)"
    elif u == "ml":
        motif = r"(\d+(?:[.,]\d+)?)\s*(?:ml|metres? lineaires?)"
    elif u == "u":
        mots = "|".join(re.escape(m) for m in article["mots_cles"])
        motif = r"(\d+)\s+(?:" + mots + r")\b"
    else:
        return []
    return sorted({nombre(q) for q in re.findall(motif, phrase_norm)})


def extraire_regles(texte, catalogue):
    demandes = []
    for ph in phrases(texte):
        pn = normaliser(ph)
        trouves = [a for a in catalogue.values()
                   if any(re.search(r"\b" + re.escape(m) + r"\b", pn) for m in a["mots_cles"])]
        morceaux = [m for m in re.split(r",|;| et | puis | avec ", pn) if m.strip()]
        for a in trouves:
            # La quantité doit être dans le même bout de phrase que la prestation...
            qs = []
            for m in morceaux:
                if any(re.search(r"\b" + re.escape(k) + r"\b", m) for k in a["mots_cles"]):
                    qs += quantites(m, a)
            if not qs:
                # ... sauf s'il n'y a dans la phrase qu'une prestation de cette unité.
                meme_unite = [b for b in trouves if b["unite"] == a["unite"]]
                if len(meme_unite) == 1:
                    qs = quantites(pn, a)
            qs = sorted(set(qs))
            demandes.append({
                "phrase_source": ph,
                "description": a["designation"],
                "code_catalogue": a["code"],
                "quantite": qs[0] if len(qs) == 1 else None,
                "unite": a["unite"] if len(qs) == 1 else None,
                "ambigu": len(qs) > 1,
            })
        if not trouves and any(re.search(r"\b" + v, pn) for v in VERBES_TRAVAUX):
            demandes.append({"phrase_source": ph, "description": ph, "code_catalogue": None,
                             "quantite": None, "unite": None, "ambigu": False})
    return {"demandes": demandes}


# ---------- extraction : mode Claude ----------

SCHEMA = {
    "type": "object",
    "properties": {
        "demandes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "phrase_source": {"type": "string"},
                    "description": {"type": "string"},
                    "code_catalogue": {"type": ["string", "null"]},
                    "quantite": {"type": ["number", "null"]},
                    "unite": {"type": ["string", "null"]},
                },
                "required": ["phrase_source", "description", "code_catalogue", "quantite", "unite"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["demandes"],
    "additionalProperties": False,
}


def extraire_claude(texte, catalogue, appeler=None):
    """`appeler(prompt) -> dict` peut être remplacé (tests). Sinon : API Claude."""
    liste = "\n".join(f"- {a['code']} : {a['designation']} (unité : {a['unite']})"
                      for a in catalogue.values() if a["mots_cles"])
    prompt = (
        "Tu lis une demande de devis de travaux. Liste chaque prestation demandée.\n"
        "Pour chacune :\n"
        "- phrase_source : la phrase du client, recopiée MOT POUR MOT ;\n"
        "- code_catalogue : un code de la liste ci-dessous, ou null si aucun ne correspond ;\n"
        "- quantite et unite : seulement si le client les écrit dans cette phrase, sinon null.\n"
        "Ne donne aucun prix. N'invente aucune quantité.\n\n"
        f"Catalogue :\n{liste}\n\nDemande du client :\n<<<\n{texte}\n>>>"
    )
    if appeler is None:
        appeler = _appeler_api
    return appeler(prompt)


def _appeler_api(prompt):
    import anthropic
    client = anthropic.Anthropic()
    rep = client.messages.create(
        model="claude-opus-5-5",
        max_tokens=4000,
        messages=[{"role": "user", "content": prompt}],
        output_config={"format": {"type": "json_schema", "schema": SCHEMA}},
    )
    texte = next(b.text for b in rep.content if b.type == "text")
    return json.loads(texte)


# ---------- contrôles + devis (communs aux deux modes) ----------

def construire_devis(texte, extraction, catalogue):
    email_norm = normaliser(texte)
    lignes, hors_catalogue, questions, rejets = [], [], [], []
    vus = set()

    for d in extraction["demandes"]:
        src = d.get("phrase_source") or ""
        # Règle 4 : la phrase doit exister telle quelle dans l'e-mail.
        if not src or normaliser(src) not in email_norm:
            rejets.append({"demande": d, "raison": "phrase introuvable dans l'e-mail"})
            continue
        code = d.get("code_catalogue")
        if code is None:
            hors_catalogue.append({"demande": d.get("description") or src, "phrase_source": src})
            continue
        # Règle 1 : un code inconnu n'est jamais chiffré.
        if code not in catalogue:
            hors_catalogue.append({"demande": d.get("description") or src, "phrase_source": src,
                                   "note": f"code « {code} » absent du catalogue"})
            continue
        art = catalogue[code]
        if code in vus:
            questions.append(f"« {art['designation']} » est demandé plusieurs fois : "
                             "s'agit-il de pièces différentes ? Quelles surfaces ?")
            continue
        vus.add(code)
        q, u = d.get("quantite"), d.get("unite")
        # Règle 3 : quantité présente dans la phrase, et dans la bonne unité.
        ok = (q is not None and u is not None
              and u.replace("²", "2") == art["unite"]
              and _nombre_dans(q, src))
        if not ok:
            raison = "plusieurs quantités possibles" if d.get("ambigu") else "quantité non précisée"
            questions.append(f"{art['designation']} : quelle quantité en {UNITES[art['unite']]} ? "
                             f"({raison} — « {src} »)")
            lignes.append({**_ligne(art, None), "phrase_source": src})
            continue
        lignes.append({**_ligne(art, q), "phrase_source": src})

    # Forfaits du catalogue (sans mots-clés) : ajoutés une fois, par règle du catalogue.
    for art in catalogue.values():
        if art["unite"] == "forfait" and not art["mots_cles"]:
            lignes.append({**_ligne(art, 1), "phrase_source": "(règle du catalogue)"})

    total = round(sum(l["total_ht"] for l in lignes if l["total_ht"] is not None), 2)
    complet = all(l["total_ht"] is not None for l in lignes) and not hors_catalogue
    return {"lignes": lignes, "hors_catalogue": hors_catalogue, "questions": questions,
            "rejets": rejets, "total_ht_partiel": total, "complet": complet}


def _nombre_dans(q, phrase):
    entier = int(q) if float(q).is_integer() else None
    formes = {str(q), str(q).replace(".", ",")} | ({str(entier)} if entier is not None else set())
    nombres = set(re.findall(r"\d+(?:[.,]\d+)?", phrase))
    return bool(formes & nombres)


def _ligne(art, q):
    return {"code": art["code"], "designation": art["designation"], "unite": art["unite"],
            "quantite": q, "prix_unitaire_ht": art["prix_ht"],
            "total_ht": round(q * art["prix_ht"], 2) if q is not None else None}


# ---------- sortie ----------

def euros(x):
    return f"{x:,.2f} €".replace(",", " ").replace(".", ",")


def en_markdown(devis, nom_demande):
    o = [f"# BROUILLON de devis — {nom_demande}", "",
         "> Préparé automatiquement. **À relire et valider par l'artisan avant tout envoi.**",
         "> Tous les prix viennent du catalogue. Aucun prix n'a été inventé.", "",
         "| Code | Prestation | Qté | Unité | PU HT | Total HT |", "|---|---|---:|---|---:|---:|"]
    for l in devis["lignes"]:
        qte = "**?**" if l["quantite"] is None else f"{l['quantite']:g}"
        tot = "**à compléter**" if l["total_ht"] is None else euros(l["total_ht"])
        o.append(f"| {l['code']} | {l['designation']} | {qte} | {UNITES[l['unite']]} | "
                 f"{euros(l['prix_unitaire_ht'])} | {tot} |")
    etat = "" if devis["complet"] else " (partiel : des lignes restent à compléter)"
    o += ["", f"**Total HT : {euros(devis['total_ht_partiel'])}**{etat}",
          "", "TVA : à appliquer selon la situation du chantier (à confirmer par l'artisan).", ""]
    if devis["hors_catalogue"]:
        o += ["## Hors catalogue (aucun prix proposé)", ""]
        o += [f"- {h['phrase_source']}" + (f" — {h['note']}" if h.get("note") else "")
              for h in devis["hors_catalogue"]] + [""]
    if devis["questions"]:
        o += ["## Questions à poser au client", ""]
        o += [f"{i}. {q}" for i, q in enumerate(devis["questions"], 1)] + [""]
    if devis["rejets"]:
        o += ["## Rejeté par les contrôles", ""]
        o += [f"- {r['demande'].get('description')} — {r['raison']}" for r in devis["rejets"]] + [""]
    o += ["## Trace (d'où vient chaque ligne)", ""]
    o += [f"- {l['code']} ← « {l['phrase_source']} »" for l in devis["lignes"]]
    return "\n".join(o) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("demande")
    p.add_argument("--mode", choices=["regles", "claude"], default="regles")
    p.add_argument("--catalogue", default=str(ICI / "catalogue.csv"))
    p.add_argument("--sortie", default=str(ICI / "sorties"))
    a = p.parse_args(argv)

    if a.mode == "claude" and not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Mode claude : ANTHROPIC_API_KEY manquante. Utilise --mode regles.")
    texte = Path(a.demande).read_text(encoding="utf-8")
    cat = lire_catalogue(a.catalogue)
    ext = extraire_claude(texte, cat) if a.mode == "claude" else extraire_regles(texte, cat)
    devis = construire_devis(texte, ext, cat)

    nom = Path(a.demande).stem
    sortie = Path(a.sortie)
    sortie.mkdir(exist_ok=True)
    md = en_markdown(devis, nom)
    (sortie / f"{nom}_devis.md").write_text(md, encoding="utf-8")
    journal = {"date": datetime.now().isoformat(timespec="seconds"), "mode": a.mode,
               "demande": a.demande, "extraction": ext, "devis": devis}
    (sortie / f"{nom}_journal.json").write_text(
        json.dumps(journal, ensure_ascii=False, indent=2), encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(md)


if __name__ == "__main__":
    main()
