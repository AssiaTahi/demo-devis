# Démo : agent de devis qui n'invente jamais un prix

Un client envoie un e-mail (« repeindre les murs, 45 m², enlever le carrelage… »).
L'agent prépare un **brouillon de devis** que l'artisan relit et valide.

## Ce qui est garanti par le code (pas par l'IA)

1. **Les prix viennent uniquement du catalogue** de l'artisan (`catalogue.csv`).
2. **Une demande hors catalogue n'a pas de prix** : elle est listée « à chiffrer par l'artisan ».
3. **Une quantité absente ou douteuse devient une question au client**, jamais une supposition.
4. **Chaque ligne garde la phrase exacte du client** qui la justifie. Si l'IA cite une phrase
   qui n'est pas dans l'e-mail, la ligne est rejetée.

Le résultat n'est jamais envoyé automatiquement : c'est un brouillon.

## Voir un résultat sans rien installer

- [Demande 1](exemples/demande_1.txt) → [brouillon de devis](exemples/resultat_demande_1.md)
- [Demande 2](exemples/demande_2.txt) → [brouillon de devis](exemples/resultat_demande_2.md)

## Essayer

```
python devis.py exemples/demande_1.txt
python devis.py exemples/demande_2.txt
python test_devis.py
```

Le brouillon (`.md`) et un journal complet (`.json`) sont écrits dans `sorties/`.

- `--mode regles` (par défaut) : fonctionne hors ligne, sans clé, avec les mots-clés du catalogue.
- `--mode claude` : Claude lit l'e-mail (comprend mieux les formulations libres). Il faut une clé
  `ANTHROPIC_API_KEY`. Les réponses de Claude passent par les **mêmes contrôles** : il ne peut
  choisir qu'un code du catalogue et ne donne jamais de prix.

## Limites (honnêtes)

- Le catalogue fourni est un **exemple aux prix fictifs**. Pour un vrai client, on part de son catalogue.
- Le mode règles ne comprend que les mots-clés prévus : dans le doute, il pose une question.
- Pas encore de lecture directe de la boîte mail ni d'export PDF : ce sont les étapes suivantes
  selon les outils du client.
