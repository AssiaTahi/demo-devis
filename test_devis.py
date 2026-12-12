"""Tests de la démo. Lancer : python -m pytest -q  (ou python test_devis.py)"""

from pathlib import Path

import devis

ICI = Path(__file__).resolve().parent
CAT = devis.lire_catalogue()


def lancer_regles(texte):
    return devis.construire_devis(texte, devis.extraire_regles(texte, CAT), CAT)


def ligne(d, code):
    return next(l for l in d["lignes"] if l["code"] == code)


def test_prix_viennent_du_catalogue():
    d = lancer_regles("Repeindre les murs, 10 m2.")
    l = ligne(d, "PEINT-MUR")
    assert l["prix_unitaire_ht"] == CAT["PEINT-MUR"]["prix_ht"]
    assert l["total_ht"] == round(10 * CAT["PEINT-MUR"]["prix_ht"], 2)


def test_hors_catalogue_sans_prix():
    d = lancer_regles("Je veux installer une climatisation.")
    assert len(d["hors_catalogue"]) == 1
    assert all(l["code"] == "DEPLACEMENT" for l in d["lignes"])
    assert not d["complet"]


def test_quantite_absente_devient_question():
    d = lancer_regles("Repeindre le plafond du salon.")
    assert ligne(d, "PEINT-PLAF")["total_ht"] is None
    assert any("plafond" in q.lower() for q in d["questions"])


def test_quantite_pas_volee_a_une_autre_prestation():
    d = lancer_regles("Du parquet (30 m2) avec les plinthes, et repeindre le plafond.")
    assert ligne(d, "PARQ-POSE")["quantite"] == 30
    assert ligne(d, "PEINT-PLAF")["quantite"] is None
    assert ligne(d, "PLINTHE")["quantite"] is None   # m2 n'est pas une quantité en ml


def test_exemple_1_complet():
    texte = (ICI / "exemples" / "demande_1.txt").read_text(encoding="utf-8")
    d = lancer_regles(texte)
    assert ligne(d, "PEINT-MUR")["quantite"] == 45
    assert ligne(d, "CARR-DEPOSE")["quantite"] == 12
    assert ligne(d, "PRISE")["quantite"] == 3
    assert d["total_ht_partiel"] == 45 * 24 + 12 * 18 + 3 * 85 + 60


# --- mode Claude, avec un faux modèle qui essaie de tricher ---

def lancer_faux_claude(texte, reponse):
    ext = devis.extraire_claude(texte, CAT, appeler=lambda prompt: reponse)
    return devis.construire_devis(texte, ext, CAT)


TEXTE = "Bonjour. Repeindre les murs du salon, 20 m2. Changer la porte."


def test_claude_phrase_inventee_rejetee():
    d = lancer_faux_claude(TEXTE, {"demandes": [
        {"phrase_source": "Repeindre toute la maison, 200 m2.", "description": "peinture",
         "code_catalogue": "PEINT-MUR", "quantite": 200, "unite": "m2"}]})
    assert len(d["rejets"]) == 1
    assert d["total_ht_partiel"] == 60  # seul le forfait


def test_claude_code_invente_pas_chiffre():
    d = lancer_faux_claude(TEXTE, {"demandes": [
        {"phrase_source": "Changer la porte.", "description": "porte",
         "code_catalogue": "PORTE-999", "quantite": None, "unite": None}]})
    assert len(d["hors_catalogue"]) == 1
    assert "PORTE-999" not in [l["code"] for l in d["lignes"]]


def test_claude_quantite_inventee_devient_question():
    d = lancer_faux_claude(TEXTE, {"demandes": [
        {"phrase_source": "Repeindre les murs du salon, 20 m2.", "description": "peinture",
         "code_catalogue": "PEINT-MUR", "quantite": 35, "unite": "m2"}]})
    assert ligne(d, "PEINT-MUR")["total_ht"] is None
    assert d["questions"]


def test_claude_prix_propose_ignore():
    d = lancer_faux_claude(TEXTE, {"demandes": [
        {"phrase_source": "Repeindre les murs du salon, 20 m2.", "description": "peinture",
         "code_catalogue": "PEINT-MUR", "quantite": 20, "unite": "m2", "prix_ht": 1.0}]})
    assert ligne(d, "PEINT-MUR")["prix_unitaire_ht"] == CAT["PEINT-MUR"]["prix_ht"]
    assert ligne(d, "PEINT-MUR")["total_ht"] == 20 * CAT["PEINT-MUR"]["prix_ht"]


if __name__ == "__main__":
    tests = [f for n, f in sorted(globals().items()) if n.startswith("test_")]
    for t in tests:
        t()
        print("ok ", t.__name__)
    print(f"{len(tests)} tests réussis")
