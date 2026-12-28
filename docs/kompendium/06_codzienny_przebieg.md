# 6. Codzienny przebieg w chmurze

Od 27 grudnia 2026 prognoza liczy się codziennie w Google Cloud, bez udziału komputera
autora. Ten rozdział opisuje, co dzieje się każdego dnia i dlaczego tak to zbudowaliśmy.

## 6.1 Doba krok po kroku (czas polski)

| godzina | co się dzieje |
|---|---|
| po północy | PSE uzupełnia dane za wczoraj (ostatni kwadrans bywa przez chwilę pusty) |
| ok. 9:00 | PSE publikuje swoją prognozę na jutro |
| **10:00** | **Cloud Scheduler** uruchamia zadanie **Cloud Run** `kse-daily-forecast` |
| 10:00–10:01 | krok 1, `update-data`: dane PSE i prognozy pogody do wczoraj |
| ok. 10:01–10:03 | krok 2, `forecast`: nauka 15 modeli i prognoza na jutro |
| ok. 10:03 | krok 3, `load-bq`: surowe pliki trafiają do BigQuery (`kse_raw`) |
| ok. 10:03–10:04 | krok 4, `dbt build`: tabele dla strony i nadzoru, ok. 60 testów danych |
| od ok. 10:04 | strona pokazuje nową prognozę i wczorajszy wynik |

Cały przebieg trwa ok. 4 minuty. Godziny kroków są przybliżone.

**Rozliczenie wczorajszej doby:** rzeczywiste zapotrzebowanie za wczoraj PSE publikuje po każdej
godzinie, a pełną dobę mamy następnego dnia rano. Dlatego o 10:00 dbt liczy błędy prognozy na
wczoraj i strona pokazuje je od razu po przebiegu.

## 6.2 Elementy w chmurze

- **Cloud Scheduler:** budzik w chmurze. Codziennie o 10:00 czasu polskiego wywołuje zadanie.
  Strefa czasowa jest ustawiona na Europe/Warsaw, więc przy zmianie czasu godzina się nie
  przesuwa.
- **Cloud Run (zadanie, job):** uruchamia kontener (gotowy obraz z kodem i bibliotekami), który
  wykonuje skrypt `cloud/run_pipeline.sh` z czterema krokami. Maszyna ma 4 procesory i 8 GB
  pamięci i istnieje tylko na czas przebiegu, więc płaci się za minuty, a nie za całą dobę.
  Limit czasu 1 h, przy błędzie do 2 ponowień całości.
- **Obraz kontenera:** budowany przez Cloud Build i przechowywany w Artifact Registry. Ma dwa
  osobne środowiska Pythona: jedno dla pakietu `kse_forecast` (z bibliotekami do modelu) i jedno
  dla dbt. Osobne, bo ich zależności mogłyby się gryźć.
- **Bucket Cloud Storage:** prywatny dysk w chmurze z folderem `data/` (dane surowe, tabela cech,
  historia prognoz). Montowany w kontenerze jak zwykły folder (gcsfuse), więc kod działa bez zmian
  tak samo jak na komputerze. To bucket jest **źródłem prawdy** dla danych i historii prognoz.
- **BigQuery:** baza danych, z której czyta strona i asystent (rozdział 7).
- **Konta techniczne bez kluczy:** każdy element ma własne konto z najmniejszymi potrzebnymi
  uprawnieniami (np. przebieg może pisać do BigQuery i do bucketu, budzik może tylko uruchomić to
  jedno zadanie, strona może tylko czytać). Nigdzie nie ma pliku z kluczem.

**Każdy krok można bezpiecznie powtórzyć:** pobieranie jest przyrostowe, plik prognozy na jutro
jest nadpisywany, a BigQuery i dbt odtwarzają tabele w całości. Dzięki temu ponowienie po błędzie
niczego nie dubluje. To się nazywa **idempotentność**.

**`set -e` w skrypcie:** pierwszy krok, który się nie uda, zatrzymuje całość, a Cloud Run oznacza
przebieg jako nieudany i próbuje ponownie. Lepiej nie mieć nowej prognozy, niż opublikować ją
z niepełnych danych.

## 6.3 Dlaczego Cloud Run, a nie komputer albo Airflow

- **Na komputerze** (najpierw Airflow w Dockerze, rozdział 7) prognoza liczyła się tylko wtedy,
  gdy komputer był włączony. Strona publiczna potrzebuje prognozy codziennie.
- **Pełny Airflow w chmurze** (Cloud Composer) kosztuje co najmniej kilkaset złotych miesięcznie (szacunek z cennika, nie sprawdzaliśmy go na koncie), a przy
  jednym codziennym zadaniu z 4 krokami nie daje nic, czego nie daje budzik + zadanie.
- **Cloud Run + Scheduler** kosztuje grosze, bo płaci się za ok. 4 minuty dziennie.

Airflow został w repozytorium (i działa lokalnie), ale jest **wstrzymany**, bo dwa źródła
nadpisywałyby sobie prognozy w BigQuery.

## 6.4 Bezpiecznik kosztów

Chmura płaci się za zużycie, więc błąd (albo włamanie) mógłby wygenerować duży rachunek. Dlatego:

- **budżet na całe konto rozliczeniowe 50 zł miesięcznie**, liczony bez darmowych środków, z
  mailami przy 10 i 50 zł,
- przy 50 zł **automatyczna funkcja odpina projekty od rozliczeń**, czyli wszystko się zatrzymuje,
  zanim koszt urośnie,
- Google raportuje koszty z opóźnieniem, więc to nie jest limit co do złotówki, ale chroni przed
  dużymi kwotami.

Oczekiwany koszt to ok. 1 zł miesięcznie (głównie przechowywanie obrazu kontenera). Konto działa
na okresie próbnym Google Cloud.

## Pojęcia z tego rozdziału

- **Cloud Scheduler:** usługa uruchamiająca zadania o ustalonych porach (jak cron).
- **Cloud Run (job):** uruchamianie kontenera na żądanie, z płatnością za czas działania.
- **Kontener, obraz:** spakowany program razem ze wszystkimi bibliotekami; obraz to szablon,
  kontener to uruchomiona kopia.
- **Bucket:** pojemnik na pliki w Cloud Storage.
- **Idempotentność:** wykonanie kroku drugi raz daje ten sam wynik co raz.
- **Najmniejsze uprawnienia:** każde konto ma tylko te prawa, których naprawdę potrzebuje.
