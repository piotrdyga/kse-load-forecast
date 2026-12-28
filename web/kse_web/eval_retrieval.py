"""Retrieval test: does the documentation search find a relevant piece in its top 4?

40 visitor-style questions, each with the sections that answer it, as (file name, title start).
A hit = one of the top-k chunks comes from one of them. No API calls, free, runs in a second:
    cd web; python -m kse_web.eval_retrieval

Result 2026-12-28 (knowledge.json with the compendium, 141 chunks): BM25 36/40, MRR 0.76.
Compared the same day, not adopted: embeddings (paraphrase-multilingual-MiniLM-L12-v2, ONNX,
mean pooling) 27/40, MRR 0.50; hybrid BM25 + embeddings (reciprocal rank fusion) 35/40, 0.68.
The embedding search also needed about 760 MB of memory (the website has 512 MB).
"""

from kse_web.knowledge import index

Q = [
    (
        "Dlaczego model uczy się na prognozie pogody, a nie na prawdziwej pogodzie?",
        [("01_dane", "1.5 Pogoda: Open-Meteo i trzy rodzaje danych › Najważniejsza"), ("CLAUDE", "Dane")],
    ),
    (
        "Skąd bierzecie dane o zużyciu prądu?",
        [("01_dane", "1.2"), ("README", "Data"), ("model_explained", "Co prognozujemy")],
    ),
    ("Dlaczego najkrótszy lag to 48 godzin?", [("02_cechy", "2.4"), ("model_explained", "Jakie informacje")]),
    ("Jak liczona jest pogoda dla całej Polski?", [("01_dane", "1.6"), ("CLAUDE", "Dane")]),
    ("Dlaczego Warszawa ma największą wagę?", [("01_dane", "1.6")]),
    (
        "Czemu model słabo działa zimą przy mrozie?",
        [
            ("04_sprawdzanie", "4.6"),
            ("10_", "10.1"),
            ("model_explained", "Mocne"),
            ("CLAUDE", "Aktualne wyniki"),
        ],
    ),
    ("Co to jest bezwładność cieplna?", [("02_cechy", "2.5"), ("model_explained", "Jakie informacje")]),
    (
        "Dlaczego średnia z kilku modeli zamiast jednego?",
        [("03_modele", "3.4"), ("model_explained", "Jaki to model"), ("README", "Models")],
    ),
    ("Po co pięć ziaren losowości?", [("03_modele", "3.4"), ("04_sprawdzanie", "4.4")]),
    ("Co to jest cel względny?", [("03_modele", "3.3"), ("model_explained", "Jaki to model")]),
    (
        "Jak sprawdzaliście model?",
        [("04_sprawdzanie", "4.3"), ("model_explained", "Jak sprawdzaliśmy"), ("CLAUDE", "Metodologia")],
    ),
    (
        "Dlaczego nie losowy podział na trening i test?",
        [("04_sprawdzanie", "4.3"), ("CLAUDE", "Metodologia")],
    ),
    (
        "Jak wypadł test końcowy na holdoucie?",
        [("04_sprawdzanie", "4.7"), ("CLAUDE", "Końcowy test"), ("README", "Final holdout")],
    ),
    ("Co to jest holdout?", [("04_sprawdzanie", "4.2"), ("04_sprawdzanie", "Pojęcia"), ("10_", "10.5")]),
    (
        "Dlaczego model zaniża prognozy?",
        [("04_sprawdzanie", "4.7"), ("05_prognoza", "5.2"), ("CLAUDE", "Końcowy test"), ("10_", "10.1")],
    ),
    (
        "Dlaczego model uczy się od nowa codziennie?",
        [("05_prognoza", "5.2"), ("model_explained", "Jaki to model")],
    ),
    (
        "O której godzinie liczona jest prognoza?",
        [("06_codzienny", "6.1"), ("05_prognoza", "5.4"), ("README", "Daily pipeline")],
    ),
    (
        "Kiedy PSE publikuje swoją prognozę?",
        [
            ("model_explained", "Co prognozujemy"),
            ("05_prognoza", "5.1"),
            ("06_codzienny", "6.1"),
            ("01_dane", "1.2"),
        ],
    ),
    (
        "Gdzie działa codzienna prognoza w chmurze?",
        [("06_codzienny", "6.2"), ("README", "Daily pipeline"), ("README", "Architecture")],
    ),
    ("Ile kosztuje utrzymanie projektu?", [("10_", "10.4"), ("06_codzienny", "6.4"), ("09_strona", "9.5")]),
    ("Do czego służy dbt?", [("07_warstwa", "7.2"), ("README", "Architecture")]),
    ("Dlaczego Airflow jest wstrzymany?", [("07_warstwa", "7.4"), ("06_codzienny", "6.3")]),
    ("Co to jest dryf danych?", [("08_nadzor", "8.3"), ("monitoring", "2. Input drift"), ("10_", "10.5")]),
    ("Kiedy powstanie nowa wersja modelu?", [("08_nadzor", "8.5"), ("monitoring", "4. Rule")]),
    ("Kiedy zapala się alarm w monitoringu?", [("08_nadzor", "8.2"), ("monitoring", "1. Errors")]),
    (
        "Jak działa asystent i skąd bierze liczby?",
        [("09_strona", "9.2"), ("README", "Website (FastAPI) › AI")],
    ),
    ("Czy asystent zapisuje moje pytania?", [("09_strona", "9.4")]),
    ("Ile pytań mogę zadać?", [("09_strona", "9.5"), ("README", "Website (FastAPI) › AI")]),
    ("Jakie cechy ma model?", [("model_explained", "Jakie informacje"), ("02_cechy", "2.")]),
    ("Co najbardziej wpływa na prognozę?", [("model_explained", "Co najbardziej"), ("02_cechy", "2.6")]),
    (
        "Jak dokładna jest prognoza temperatury?",
        [("01_dane", "1.5 Pogoda: Open-Meteo i trzy rodzaje danych › Jak dokładna"), ("CLAUDE", "Dane")],
    ),
    ("Dlaczego wszystko liczycie w UTC?", [("01_dane", "1.2"), ("01_dane", "Pojęcia")]),
    ("Co się dzieje w dni zmiany czasu?", [("01_dane", "1.2"), ("05_prognoza", "5.1")]),
    ("Dlaczego sieć neuronowa a nie LSTM?", [("03_modele", "3.4"), ("README", "Models › Why")]),
    ("Jakie hiperparametry stroiliście i czym?", [("03_modele", "3.5"), ("README", "Models")]),
    (
        "Co to jest dzień mostowy?",
        [
            ("02_cechy", "2.2"),
            ("10_", "10.5"),
            ("model_explained", "Pojęcia"),
            ("model_explained", "Jakie informacje"),
        ],
    ),
    (
        "Jak model radzi sobie w święta?",
        [
            ("04_sprawdzanie", "4.6"),
            ("10_", "10.1"),
            ("model_explained", "Mocne"),
            ("02_cechy", "2.2"),
            ("CLAUDE", "Aktualne wyniki"),
        ],
    ),
    ("Czym jest MAE?", [("04_sprawdzanie", "4.1"), ("model_explained", "Pojęcia"), ("10_", "10.5")]),
    ("Jak testujecie asystenta?", [("09_strona", "9.6")]),
    ("Co to jest RAG?", [("09_strona", "9.3"), ("09_strona", "Pojęcia"), ("10_", "10.5")]),
]


def relevant(chunk, rel):
    return any(f in chunk["file"] and chunk["title"].startswith(t) for f, t in rel)


def main(k: int = 4) -> None:
    idx = index()
    hits, rr, miss = 0, 0.0, []
    for q, rel in Q:
        res = idx.search(q, k)
        ranks = [i for i, c in enumerate(res) if relevant(c, rel)]
        if ranks:
            hits += 1
            rr += 1 / (ranks[0] + 1)
        else:
            miss.append((q, [c["title"][:50] for c in res]))
    print(f"BM25: hit@{k} {hits}/{len(Q)}, MRR {rr / len(Q):.2f}")
    for q, got in miss:
        print("  MISS", q, "->", got)


if __name__ == "__main__":
    main()
