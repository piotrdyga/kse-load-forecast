# Kompendium projektu „Prognoza KSE”

Pełny opis projektu krok po kroku, od surowych danych do strony z asystentem AI. Każda ważna
decyzja ma tu powód i odrzuconą alternatywę, a pojęcia są wyjaśnione przy pierwszym użyciu.
Liczby pochodzą z kodu i z wyników zapisanych w repozytorium. Gdy czegoś nie dało się sprawdzić,
jest to wyraźnie zaznaczone.

Kompendium ma dwóch czytelników: człowieka, który chce zrozumieć projekt, i asystenta AI na stronie, który szuka w nim odpowiedzi na pytania „jak” i „dlaczego”.

## Spis treści

1. **Dane** (`01_dane.md`): co prognozujemy, skąd są dane o zapotrzebowaniu i o pogodzie, jakie
   mają pułapki i jak je pilnujemy.
2. **Cechy** (`02_cechy.md`): z jakich 19 informacji korzysta model, jak je liczymy i dlaczego akurat te.
3. **Modele** (`03_modele.md`): kandydaci (prognoza naiwna, las losowy, XGBoost, sieć neuronowa), cel względny,
   średnia z trzech modeli i z pięciu ziaren losowości, strojenie hiperparametrów.
4. **Sprawdzanie wyników** (`04_sprawdzanie_wynikow.md`): walidacja w czasie na 14 miesiącach, szum wyniku, jednorazowy test
   końcowy i to, co z niego wynika.
5. **Prognoza na jutro** (`05_prognoza_na_jutro.md`): co dokładnie dzieje się przy liczeniu jednej prognozy i dlaczego model
   uczy się od nowa codziennie.
6. **Codzienny przebieg w chmurze** (`06_codzienny_przebieg.md`): Cloud Scheduler, Cloud Run, bucket z danymi, BigQuery,
   godzina po godzinie; bezpiecznik kosztów.
7. **Warstwa danych i narzędzia** (`07_warstwa_danych_i_narzedzia.md`): BigQuery, dbt (warstwy i testy), Docker, Airflow (i dlaczego
   jest wstrzymany), MLflow, GitHub Actions.
8. **Nadzór nad modelem** (`08_nadzor_nad_modelem.md`): błędy z 28 dni, dryf danych wejściowych, reguła decyzji o wersji 2.
9. **Strona i asystent AI** (`09_strona_i_asystent.md`): FastAPI, strony, API, jak działa asystent (narzędzia, wyszukiwanie
   w dokumentacji, pamięć rozmowy, limity), jak go testujemy.
10. **Ograniczenia, koszty i słowniczek** (`10_ograniczenia_koszty_slowniczek.md`): słabe strony modelu, czego projekt nie robi, rząd
    wielkości kosztów, wszystkie pojęcia w jednym miejscu.
