# CLAUDE.md – kontekst projektu dla Claude

## Sposób pracy

- Komunikacja **po polsku**; kod, nazwy plików, kolumn i commity po angielsku.
- Dostarczaj kompletny, działający kod i zawsze krótko wyjaśniaj, **co robi i dlaczego** (kluczowe decyzje).
- Przy ważnych decyzjach dodaj jednozdaniowe uzasadnienie biznesowe / techniczne.
- Komendy terminala (PowerShell) podawaj pojedynczo, z krótkim wyjaśnieniem.
- Notebooki: dodawaj komórki Markdown z opisem po polsku.
- Rzetelnie raportuj wyniki: nie zakładaj, że coś pobije benchmark, dopóki nie zostanie policzone.
- Przy większych zmianach (struktura repo, usuwanie plików, zmiana podejścia) najpierw zapytaj.
- Jeśli istnieje `CLAUDE.local.md` (lokalny, poza gitem), uwzględnij go.

## Cel projektu

Godzinowa prognoza zapotrzebowania na moc w Krajowym Systemie Elektroenergetycznym (KSE) **na jutro** (24 wartości), porównywana z oficjalną prognozą PSE (`load_fcst`).

Docelowo projekt end-to-end uruchamiany przez `docker compose up`: GCP (GCS + BigQuery), dbt, Airflow, MLflow, FastAPI, Docker, GitHub Actions, ewentualnie RAG. Na razie etap: pakiet `kse_forecast` (pipeline danych, cechy, CV) + notebooki analityczne.

### Wizja końcowa (ustalenia z 2026-11-30)

- **Strona internetowa** (prosta, publiczna, do portfolio): prognoza na jutro (nasza i PSE), „jak nam idzie” (prognoza a rzeczywistość, MAE w czasie), zakładka z asystentem. Backend FastAPI, hosting Cloud Run. Frontend: propozycja Streamlit (do potwierdzenia).
- **Asystent** = model językowy + **narzędzia (tool calling, zapytania SQL do BigQuery) dla liczb** + **RAG dla wyjaśnień** (metodologia, wnioski z EDA i CV, automatyczne raporty dzienne generowane przez Airflow). Sam RAG nie nadaje się do liczb.
- **Limity zapytań do asystenta:** na użytkownika oraz globalny (dzienny lub tygodniowy), do tego limit wydatków w konsoli Anthropic. Szacunkowy koszt pytania (~10 tys. tokenów wejścia, ~1,5 tys. wyjścia): Opus 5.5 ok. $0,07, Sonnet 5.5 ok. $0,035, Haiku 5.5 ok. $0,002. Model wybrać przez porównanie Sonnet i Haiku na przykładowych pytaniach (najtańszy, który odpowiada dobrze).
- **GitHub Actions:** CI (ruff + pytest przy każdym pushu) wkrótce, CD (build obrazu, deploy na Cloud Run) przy etapie Docker.
- Kolejność: model i holdout → pipeline (GCS, BigQuery, dbt, Airflow, MLflow) → FastAPI → strona → asystent.

## Dane

- **PSE API** `https://api.raporty.pse.pl/api/kse-load` (OData, bez klucza). Filtr `$filter=business_date eq 'YYYY-MM-DD'`, stronicowanie przez `nextLink`. Rekordy co 15 min (96/dobę; 92 i 100 w dni zmiany czasu). Dane dopiero od **2024-06-14**. Kolumny: `dtime` i `dtime_utc` (**koniec** kwadransa), `load_actual` (target, MW), `load_fcst` (prognoza PSE = benchmark), `business_date`.
- **Open-Meteo archive** `https://archive-api.open-meteo.com/v1/archive`: pogoda godzinowa (UTC) dla 8 miast (Warszawa, Kraków, Wrocław, Łódź, Poznań, Gdańsk, Szczecin, Katowice), średnia ważona liczbą ludności. Zmienne: temperature_2m, apparent_temperature, shortwave_radiation, cloud_cover, wind_speed_10m, precipitation.
- **Open-Meteo Previous Runs** `https://previous-runs-api.open-meteo.com/v1/forecast`: archiwalne **prognozy** pogody, model przypięty `ecmwf_ifs025` (`best_match` miesza modele i zmienia się w czasie), zmienne `*_previous_day2`, czyli wartość prognozowana 48 h wcześniej (wariant ostrożny, bo prawdziwe wyprzedzenie prognozy na jutro to do ok. 40 h). Od 2024-06-14. **Na prognozie pogody trenujemy i oceniamy** (`features.parquet`). Pogoda faktyczna zostaje tylko do porównania (`features_actual_weather.parquet`). Błąd prognozy temperatury (średnia z 8 miast, dane deweloperskie): MAE 0,58 °C, zimą 0,68, w mrozie < −5 °C ok. 1,1 °C (prognoza wtedy o ok. 0,7 °C za zimna); dla samej Warszawy 0,94 °C (24 h: 0,73, 7 dni: 2,62). Najsłabsze jest zachmurzenie (korelacja 0,78, prognoza zaniża o ok. 11 pp). Luka: w archiwum brak `cloud_cover` z `ecmwf_ifs025` 17–22.04.2026 (129 h we wszystkich miastach). Uzupełnia ją **model zapasowy** `ecmwf_ifs` (ECMWF 9 km, też `previous_day2`, `FALLBACK_MODEL` w `weather.py`); na Warszawie II–IV 2026 korelacja z modelem głównym 0,76 i MAE wobec faktycznego 21,7 pp (główny 24,0; ECMWF sprzed 4 dni 30,6). Pogody faktycznej do łatania nie używamy (leakage). Tabela cech jest kompletna (0 brakujących godzin).
- Pogoda dla Polski = średnia z 8 miast ważona ludnością miasta (Warszawa 33%, Katowice 5%). Znane słabości: Śląsk i Trójmiasto niedoważone (ludność miasta, nie aglomeracji), brak wschodu kraju.
- Folder `data/` **nie jest w gicie** (.gitignore). Odtwarza się go poleceniami `python -m kse_forecast update-data` i `python -m kse_forecast build-features`. Pierwsze pobranie trwa kilka minut (ok. 900 zapytań do PSE), kolejne dociągają tylko brakujące dni.

## Struktura repo

- `src/kse_forecast/` (pakiet instalowany przez `pip install -e .`, więc bez `sys.path.append`):
  - `config.py`: ścieżki, strefa czasowa, `HOLDOUT_START` (2026-09-01), `CV_FIRST_TEST_MONTH` (2025-07-01),
  - `pse.py`: klient PSE z ponawianiem zapytań, przyrostowe `update_load`, kontrola jakości `validate_load`,
  - `weather.py`: klient Open-Meteo, dwa źródła (`source="forecast"` z Previous Runs API, `"actual"` z archiwum), model zapasowy `FALLBACK_MODEL` uzupełniający braki prognozy, `weighted_average` (tylko godziny ze wszystkimi 8 miastami), `update_weather` (przy istniejącym pliku odświeża tylko ostatnie 7 dni; pełne ponowne pobranie wymaga usunięcia pliku),
  - `features.py`: `build_features(load, weather)`, czyli 1 wiersz = 1 godzina UTC. Lagi od 48 h wzwyż, liczone przed złączeniem z pogodą. Kalendarz w Europe/Warsaw, w tym `is_bridge_day` i `is_christmas_period` (24.12–6.01). Zestawy cech: `BASE_FEATURES` (16) i `ALL_FEATURES` (19, w tym `heating_degrees_mean_72h`: średnie stopnie grzania z 72 h, okno czasowe, NaN przy dziurze w pogodzie),
  - `validation.py`: `split_holdout`, `monthly_folds` (expanding window, 14 foldów), `fold_data`,
  - `models.py`: kandydaci (`CANDIDATES`) z interfejsem sklearn: `naive_week` (benchmark), `random_forest`, `xgboost`, `mlp`, każdy też w wariancie `_ratio` (cel `load / load_mean_7d`), oraz `ensemble` (średnia `mlp` + `mlp_ratio` + `xgboost_ratio`, wybrany model). Użytkownik świadomie wybrał tylko te trzy rodziny; LightGBM i ridge usunięte 2026-11-30 (są w historii gita),
  - `neural.py`: `EmbeddingMLPRegressor`, MLP w PyTorch z embeddingami `hour`/`dayofweek`/`month`, standaryzacja wejść i celu, strata L1, AdamW, early stopping na ostatnich 28 dniach treningu (chronologicznie), deterministyczny przy tym samym `random_state`,
  - `evaluation.py`: `metrics`, `cross_validate` (PSE dołączone jako model `pse`), `summarize`, `fold_mae`,
  - `__main__.py`: CLI `update-data`, `build-features`, `cv`.
- `tests/`: pytest (zmiana czasu, brak leakage w lagach i foldach, dni mostowe, kontrakty danych, średnia pogody, klient prognoz pogody, sieć neuronowa).
- `notebooks/`:
  - `01_eda.ipynb`: EDA, **tylko dane deweloperskie** (przed holdoutem), **na prognozie pogody** (tak jak model), 12 sekcji zakończonych wnioskiem „co z tego wynika dla modelu”; sekcja 11 porównuje prognozę pogody z faktyczną. Progi stopniodni bierze z `features.py`, nie wpisuje na sztywno,
  - `02_model_selection.ipynb`: walidacja krzyżowa kandydatów, analiza błędów (miesiące, zima, dni nietypowe, godziny), koszt niepewności pogody, permutation importance grup cech (lista grup ma `assert` zgodności z `ALL_FEATURES`: po dodaniu cechy trzeba ją dopisać do grupy), wybór modelu. Wykonanie trwa ok. 15–20 min.
- Notebooki uruchamiane z terminala: `python -m jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.kernel_name=python3 --ExecutePreprocessor.timeout=-1 notebooks\<plik>.ipynb` (na PC kernel `python3` wskazuje na `.venv`).
- Stare notebooki (pobieranie danych, pierwszy model z jednym podziałem train/test) usunięte 2026-11-23, są w historii gita. Nieśledzony `06_train_model.ipynb` (stary pojedynczy podział, test nachodził na holdout) usunięty 2026-11-30.
- Kernel `python3` w Jupyterze na laptopie wskazuje na `ds_env`. Do uruchamiania notebooków z terminala potrzebny kernel z `.venv` (np. `python -m ipykernel install --user --name kse-venv`).

## Metodologia walidacji

- **Holdout** od 2026-09-01: nie używać w EDA ani przy wyborze modelu i cech. Ocenić na nim model **raz**, na końcu prac.
- **CV:** expanding window, foldy miesięczne 2025-07 … 2026-08 (14). Model trenowany od nowa przed każdym miesiącem na wszystkich wcześniejszych danych.
- Bias = rzeczywiste − prognoza, więc **plus znaczy, że model zaniża**.

## Aktualne wyniki CV (stan na 2026-12-02, notebook 02; pogoda = prognoza 48 h w treningu i teście, 19 cech, pełne dane)

| Model | MAE [MW] | bias [MW] | foldy lepsze od PSE |
|---|---|---|---|
| PSE | 433 | −157 | – |
| **ensemble** (mlp + mlp_ratio + xgboost_ratio), wybrany | **442** | +42 | 9/14 |
| mlp_ratio | 473 | +63 | 5/14 |
| mlp | 479 | +23 | 4/14 |
| xgboost_ratio | 513 | +40 | 4/14 |
| xgboost | 528 | +110 | 2/14 |
| random_forest | 570 | +80 | 3/14 |
| random_forest_ratio | 578 | +22 | 3/14 |
| naive_week | 990 | +5 | 0/14 |

Historia zmian wyniku ensemble (szczegóły w historii gita): 458 MW (2026-11-30) → bezwładność cieplna `heating_degrees_mean_72h` (eksperyment 2026-12-01 na danych z kwietniową luką: 455 → 444; mróz < −5 °C 888 → 674; odrzucone średnie temperatury 24 h i 72 h: 459, bo szkodziły poza zimą) → progi Eurostatu (remis z 19 °C) → uzupełnienie luki w prognozie zachmurzenia (wróciło 164 h z kwietnia 2026, także PSE 429 → 433) → **442 MW**.
Rozbicie: realna poprawa modelu to tylko bezwładność cieplna (ok. −11 MW). Reszta to zmiana zbioru oceny: przywrócone godziny po Wielkanocy były łatwe dla nas (ok. 375 MW) i trudne dla PSE (ok. 650 MW); ok. 3 MW różnicy wyszło też przy liczeniu tej samej wersji na innym komputerze (Python 3.14 na PC).

Wnioski:
- **Poza zimą ensemble pobija PSE** (415 wobec 434 MW). W zwykłe dni jest na poziomie PSE (423 wobec 429). Przewaga PSE to zima (544 wobec 431); styczeń 2026: 646 wobec 408 MW.
- Mróz < −5 °C (577 h): ensemble 656, mlp_ratio 645, mlp 753, xgboost_ratio 1023, random_forest_ratio 1145 MW (PSE 411), czyli sieć ekstrapoluje dużo lepiej od drzew. Bias przy mrozie: ensemble +301, sieci +81 … +153, drzewa +670 … +710 MW (PSE +21).
- Dni nietypowe 1,4–1,9 razy gorsze niż PSE (mostowe 937 wobec 484, święta 866 wobec 530, 24.12–6.01: 767 wobec 546). Kwiecień 2026 słaby (630 wobec 473 MW, Wielkanoc).
- Od 8:00 do 23:00 ensemble jest na poziomie PSE albo lepszy (różnica od −28 do +11 MW). Cała strata jest w nocy i rano (0–7, ok. 25–70 MW).
- Koszt niepewności pogody: ensemble 435 MW (pogoda faktyczna) wobec 442 MW (prognoza), czyli tylko ok. 7 MW (sieć 20, XGBoost 2). Porównanie z PSE jest uczciwe.
- Permutation importance (ensemble, 4 foldy): kalendarz ok. 1370 MW, lag 168 h 690, lag 48 h 310, święta 255, temperatura 150, słońce/zachmurzenie 145, średnia 7 dni 80, bezwładność cieplna 22 (styczeń 57, lato 0), wiatr i opad tylko 20 MW (kandydat do usunięcia).
- Cel względny pomaga sieci i XGBoost (6 i 14 MW) i obniża bias drzew. Ensemble jest o 30 MW lepszy od najlepszego składnika.
- Wyniki są w pełni powtarzalne (te same liczby w kolejnych uruchomieniach).

## Kluczowe wnioski z EDA (notebook 01, dane deweloperskie, prognoza pogody)

- Dane kompletne: brak braków i duplikatów, doby 92/100 kwadransów to dni zmiany czasu.
- Zależność od temperatury jest liniowa przy zimnie: ok. +235 MW/°C poniżej ok. 15 °C, aż do −10 °C (na pogodzie faktycznej 240). Próg chłodzenia dane wskazują ok. 19 °C. W kodzie są **progi z Eurostatu** (link w `features.py`): grzanie 15 °C (zgodne z EDA), chłodzenie 21 °C (baza Eurostatu), ciągła formuła max(0, …). W CV 21 °C wobec 19 °C to remis.
- Zima 2025/26 dużo mroźniejsza od 2024/25 (wg prognozy min. −18,3 °C wobec −10,3 °C; 577 wobec 71 godzin poniżej −5 °C; pogoda faktyczna: −15,6 wobec −9,8 °C).
- Brak wyraźnego trendu po usunięciu wpływu temperatury.
- Dni mostowe i okres 24.12–2.01: od −9 do −22% (święto w dzień roboczy średnio −23%).
- W słoneczne letnie południa zapotrzebowanie jest niższe mimo wyższej temperatury (PV za licznikiem): na pogodzie faktycznej ok. −430 MW, na prognozie ok. −200 do −300 MW i mniej regularnie (prognoza źle przypisuje część dni).
- Autokorelacja: lag 168 h = 0,88, lag 48 h = 0,63, lag 336 h = 0,83.
- PSE: MAE ok. 410 MW, największy błąd w południe (ok. 630 MW), latem i w święta; systematycznie zawyża.

## Następne kroki (pomysły, w kolejności priorytetu)

Zrobione: prognozy pogody zamiast faktycznej (2026-11-28), nowe modele RF / XGBoost / sieć neuronowa (2026-11-30), bezwładność cieplna i progi Eurostatu (2026-12-01), model zapasowy prognozy pogody i EDA na prognozie z porównaniem z pogodą faktyczną (2026-12-02). Zima dalej jest główną słabością (544 wobec 431 u PSE).

1. Dni nietypowe: Wielkanoc i święta ruchome, osobna korekta dla dni mostowych i świąt.
2. Feature selection: ablacja grup cech w tej samej CV. **Reguła użytkownika: cecha/grupa zostaje, jeśli obniża MAE** (przy remisie rzędu kilku MW prostszy wariant). Zacząć od wiatru i opadu.
3. Strojenie hiperparametrów w tej samej CV (Optuna) i MLflow.
4. Lag DST: lagi liczone w godzinach UTC w tygodniu po zmianie czasu porównują godziny przesunięte o 1 h (drobny efekt).
5. Ocena na holdoucie, potem pipeline produkcyjny (Airflow, FastAPI, GCP, Docker). W produkcji: Forecast API z tym samym modelem (`ecmwf_ifs025`) i modelem zapasowym (`ecmwf_ifs`), archiwizować każdą pobraną prognozę pogody. W Dockerze (Linux) instalować torch w wersji CPU (komentarz w requirements.txt).

## Zasady techniczne

- **Git:** commity prosto do `main`, bez gałęzi i pull requestów. Na początku pracy `git pull`, na końcu `git push`. Projekt jest rozwijany na dwóch komputerach z Windows, więc git jest jedynym źródłem prawdy.
- **Środowisko:** `.venv` w folderze projektu (Python 3.12). Aktywacja: `.venv\Scripts\Activate.ps1`. Jeśli PowerShell blokuje skrypty: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- **Instalacja:** `pip install -r requirements.txt`, potem `pip install -e .` (pakiet w trybie edytowalnym).
- **Jakość kodu:** przed commitem `pytest` i `ruff check .` (konfiguracja w `pyproject.toml`).
- **Kernel notebooków:** w VS Code wybrać `.venv`. Domyślny kernel `python3` w systemie wskazuje na `ds_env` z miniforge.
- **requirements.txt:** tylko bezpośrednie zależności z przypiętymi wersjami (**nigdy** `pip freeze`, bo był konflikt python-dateutil i pakiety tylko pod Windows). Plik zapisywać w **UTF-8** (Notatnik domyślnie zapisuje UTF-16).
- Walidacja zawsze **w czasie** (przeszłość → przyszłość), nigdy losowa. Cechy tylko z informacji znanej w chwili prognozy.
- Czas: wszystko w UTC, kalendarz liczony w Europe/Warsaw.
- Główna metryka: MAE w MW, porównanie z `load_fcst` (PSE) i z prognozą naiwną.
