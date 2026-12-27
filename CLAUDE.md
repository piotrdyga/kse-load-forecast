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
- **GitHub Actions:** CI (ruff + pytest na Pythonie 3.12 i 3.14 przy każdym pushu) działa od 2026-12-26 (`.github/workflows/ci.yml`), CD (build obrazu, deploy na Cloud Run) przy etapie Docker.
- Kolejność: model i holdout → pipeline (GCS, BigQuery, dbt, Airflow, MLflow) → FastAPI → strona → asystent.

## Dane

- **PSE API** `https://api.raporty.pse.pl/api/kse-load` (OData, bez klucza). Filtr `$filter=business_date eq 'YYYY-MM-DD'`, stronicowanie przez `nextLink`. Rekordy co 15 min (96/dobę; 92 i 100 w dni zmiany czasu). Dane dopiero od **2024-06-14**. Kolumny: `dtime` i `dtime_utc` (**koniec** kwadransa), `load_actual` (target, MW), `load_fcst` (prognoza PSE = benchmark), `business_date`.
- **Open-Meteo archive** `https://archive-api.open-meteo.com/v1/archive`: pogoda godzinowa (UTC) dla 16 stolic województw (`VOIVODESHIP_CAPITALS` w `weather.py`). Zmienne: temperature_2m, apparent_temperature, shortwave_radiation, cloud_cover, wind_speed_10m, precipitation.
- **Open-Meteo Previous Runs** `https://previous-runs-api.open-meteo.com/v1/forecast`: archiwalne **prognozy** pogody, model przypięty `ecmwf_ifs025` (`best_match` miesza modele i zmienia się w czasie), zmienne `*_previous_day2`, czyli wartość prognozowana 48 h wcześniej (wariant ostrożny, bo prawdziwe wyprzedzenie prognozy na jutro to do ok. 40 h). Od 2024-06-14. **Na prognozie pogody trenujemy i oceniamy** (`features.parquet`). Pogoda faktyczna zostaje tylko do porównania (`features_actual_weather.parquet`). Błąd prognozy temperatury (średnia z 16 miast, dane deweloperskie): MAE 0,53 °C, zimą 0,61, w mrozie < −5 °C ok. 0,9 °C (prognoza wtedy o ok. 0,6 °C za zimna); dla samej Warszawy 0,94 °C (24 h: 0,73, 7 dni: 2,62). Średnia z wielu miast jest dokładniejsza od pojedynczego miasta, bo błędy częściowo się znoszą. Najsłabsze jest zachmurzenie (korelacja 0,81, prognoza zaniża o ok. 11 pp). Luka: w archiwum brak `cloud_cover` z `ecmwf_ifs025` 17–22.04.2026 (129 h we wszystkich miastach). Uzupełnia ją **model zapasowy** `ecmwf_ifs` (ECMWF 9 km, też `previous_day2`, `FALLBACK_MODEL` w `weather.py`); na Warszawie II–IV 2026 korelacja z modelem głównym 0,76 i MAE wobec faktycznego 21,7 pp (główny 24,0; ECMWF sprzed 4 dni 30,6). Pogody faktycznej do łatania nie używamy (leakage). Tabela cech jest kompletna (0 brakujących godzin).
- **Pogoda dla Polski** = średnia z 16 stolic województw (przy dwóch stolicach większe miasto: Bydgoszcz, Zielona Góra) ważona **zużyciem prądu w województwie bez sektora energetycznego** (GUS, Bank Danych Lokalnych, temat P1675, rok 2025: zmienna 8863 „ogółem” minus 8865 „sektor energetyczny” = dział 35 PKD, czyli elektrownie i ich potrzeby własne, oraz górnictwo; linki do API w `weather.py`). Uzasadnienie: waga ma oddawać wpływ lokalnej pogody, a elektrownie i kopalnie pracują w trybie ciągłym i zależą od zapotrzebowania całego kraju, nie od pogody w regionie (w prognozowanym zapotrzebowaniu dalej są, model zna je z lagów). Udziały m.in. Warszawa 17,6%, Katowice 14,1%, Łódź 5,7%, wschód (Lublin, Rzeszów, Białystok) 9,8%. Wagi aktualizować raz w roku (zmieniają się powoli, ludność województw o ok. 0,5% rocznie). Eksperyment 2026-12-02 (CV, ensemble): 8 miast z ludnością miasta 442,2; 16 stolic z ludnością województwa 438,8, ze zużyciem ogółem 439,0, **bez energetyki 435,7**. Sprawdzenie na tych samych danych i 3 ziarnach losowości: 439,4 wobec 444,6 MW (8 miast), lepszy przy każdym ziarnie; zysk poza zimą (ok. −9 MW), zimą w granicach szumu. Wcześniejszy pozorny zysk zimowy (mróz 656 → 607) okazał się szumem: ponowne pobranie danych zmieniło tylko opad (maks. 0,03 mm), a MAE zmieniło się o 2,4 MW, zima o 17 MW. Możliwe rozwinięcie, świadomie nietestowane (ryzyko dopasowania wag do CV): tylko gospodarstwa domowe i usługi (zmienne 8867, 8869).
- Folder `data/` **nie jest w gicie** (.gitignore). Odtwarza się go poleceniami `python -m kse_forecast update-data` i `python -m kse_forecast build-features`. Pierwsze pobranie trwa kilka minut (ok. 900 zapytań do PSE), kolejne dociągają tylko brakujące dni.

## Struktura repo

- `src/kse_forecast/` (pakiet instalowany przez `pip install -e .`, więc bez `sys.path.append`):
  - `config.py`: ścieżki, strefa czasowa, `HOLDOUT_START` (2026-09-01), `CV_FIRST_TEST_MONTH` (2025-07-01),
  - `pse.py`: klient PSE z ponawianiem zapytań, przyrostowe `update_load`, kontrola jakości `validate_load`,
  - `weather.py`: klient Open-Meteo, dwa źródła (`source="forecast"` z Previous Runs API, `"actual"` z archiwum), model zapasowy `FALLBACK_MODEL` uzupełniający braki prognozy, `CITIES` z wagami z GUS, `weighted_average` (tylko godziny ze wszystkimi 16 miastami), `update_weather` (przy istniejącym pliku odświeża tylko ostatnie 7 dni; pełne ponowne pobranie wymaga usunięcia pliku),
  - `features.py`: `build_features(load, weather)`, czyli 1 wiersz = 1 godzina UTC. Lagi od 48 h wzwyż, liczone przed złączeniem z pogodą. Kalendarz w Europe/Warsaw, w tym `is_bridge_day` i `is_christmas_period` (24.12–6.01). Zestawy cech: `BASE_FEATURES` (16) i `ALL_FEATURES` (19, w tym `heating_degrees_mean_72h`: średnie stopnie grzania z 72 h, okno czasowe, NaN przy dziurze w pogodzie),
  - `validation.py`: `split_holdout`, `monthly_folds` (expanding window, 14 foldów), `fold_data`,
  - `models.py`: kandydaci (`CANDIDATES`) z interfejsem sklearn: `naive_week` (benchmark), `random_forest`, `xgboost`, `mlp`, każdy też w wariancie `_ratio` (cel `load / load_mean_7d`), oraz `ensemble` (średnia `mlp` + `mlp_ratio` + `xgboost_ratio`, wybrany model). Użytkownik świadomie wybrał tylko te trzy rodziny; LightGBM i ridge usunięte 2026-11-30 (są w historii gita),
  - `neural.py`: `EmbeddingMLPRegressor`, MLP w PyTorch z embeddingami `hour`/`dayofweek`/`month`, standaryzacja wejść i celu, strata L1, AdamW, early stopping na ostatnich 28 dniach treningu (chronologicznie), deterministyczny przy tym samym `random_state`,
  - `evaluation.py`: `metrics`, `cross_validate` (PSE dołączone jako model `pse`), `summarize`, `fold_mae`,
  - `tuning.py`: strojenie hiperparametrów (Optuna, TPE, MedianPruner) na co drugim foldzie CV (7 z 14), dla `random_forest` (cel w MW), `xgboost` i `mlp` (cel względny); pierwsza próba to zawsze ręczne ustawienia (`MANUAL_PARAMS`). Przebieg w `data/tuning.db` (poza gitem, można wznowić), najlepsze parametry w `src/kse_forecast/hyperparams.json` (w gicie), skąd czyta je `models.py` (`tuned_params`, `MLP_PARAMS`). Architektura sieci (128-64) była ustalona wcześniej ręcznie; przestrzeń poszukiwań jest podobna do DNN z Lago, Marcjasz, De Schutter, Weron (2021), Applied Energy 293, 116983, rozdz. 4.3 (2 warstwy ukryte, Adam, early stopping, strojenie TPE). Uwaga: to praca o prognozie cen energii, nie zapotrzebowania, a jej sieć prognozuje 24 h naraz,
  - `forecast.py`: prognoza na jutro (`run_forecast`): dociąga dane PSE i archiwalne prognozy pogody, uczy ensemble **od nowa przy każdym uruchomieniu** na wszystkich danych (przepis zamrożony, zmieniają się tylko dane; uzasadnienie: model uczony raz zaniżał na holdoucie, hipoteza, że częściowo przez starzenie się; nie sprawdzono, czy douczanie to naprawia), pogodę na dziś i jutro bierze z najnowszej prognozy (Forecast API, `source="latest"` w `weather.py`, ten sam `ecmwf_ifs025` i zapas `ecmwf_ifs`; archiwalne `previous_day2` dla przyszłych godzin mają niejasne znaczenie, API zwraca je nawet na pojutrze), cechy z `build_forecast_features` (te same funkcje co w treningu, test sprawdza identyczność), dokłada prognozę PSE, jeśli opublikowana (PSE publikuje ją ok. 9:00 dnia poprzedniego). Wynik: `data/forecasts/forecast_YYYY-MM-DD.csv`. Uruchamiać rano: o północy ostatni kwadrans wczorajszej doby PSE bywa jeszcze pusty i kontrola jakości zatrzymuje pobieranie,
  - `bq.py`: surowa warstwa w BigQuery (`load_raw`): zbiór `kse_raw` (projekt GCP `kse-load-forecast`, lokalizacja EU, `GCP_PROJECT`/`BQ_RAW_DATASET`/`BQ_LOCATION` w `config.py`), tabele `pse_load`, `weather_forecast_cities`, `weather_actual_cities`, `forecasts` (wszystkie CSV z `data/forecasts`), każda 1:1 z plikiem plus `_loaded_at`. **BigQuery sandbox** (bez płatności, tak ma zostać): brak DML, więc każde ładowanie to pełne odświeżenie zadaniem load; tabele wygasają 60 dni od utworzenia, więc tabela jest usuwana i tworzona od nowa (nowe 60 dni); bez partycji (partycje starsze niż 60 dni by znikały). Logowanie przez ADC (`gcloud auth application-default login`, na ekranie zgody zaznaczyć wszystkie uprawnienia), żadnych kluczy w repo. Komenda `load-bq` używa `truststore`, jeśli jest zainstalowany (Avast na PC), z weryfikacją certyfikatów. Pierwsze ładowanie 2026-12-27: 88 900 / 355 584 / 355 200 / 48 wierszy, zgodne z plikami. Transformacje robi dbt (`dbt/`, niżej),
  - `__main__.py`: CLI `update-data`, `build-features`, `cv`, `holdout` (jedna końcowa ocena, wykonana 2026-12-26), `forecast` (prognoza na jutro; `--day`, `--no-update`), `tune` (wszystkie modele ok. 50 min; `--model`, `--trials`, `--study` dla badań testowych, które nie zapisują parametrów).
- `dbt/` (od 2026-12-27): projekt dbt (`kse`) nad `kse_raw`, uruchamiany **tylko w Dockerze**: `docker compose run --rm dbt build` (modele + testy, ok. 30 s), także `debug`, `source freshness`. Usługa `dbt` ma profil compose `dbt`, więc `docker compose up` jej nie uruchamia. Obraz `dbt/Dockerfile` (python:3.12-slim, dbt-core 1.12.8, dbt-bigquery 1.12.5, `dbt/requirements.txt`), katalog `dbt/` montowany z dysku. Logowanie: plik ADC `%APPDATA%\gcloud\application_default_credentials.json` montowany tylko do odczytu w chwili uruchomienia (`GOOGLE_APPLICATION_CREDENTIALS`), nigdy w obrazie ani w repo; `profiles.yml` w repo (metoda `oauth`, bez sekretów). **Dlaczego nie w .venv:** na PC Avast zamyka nowy `dbt.exe` w piaskownicy i system pada (3 niebieskie ekrany 0x50 2026-12-27), więc dbt usunięty z `.venv`. Warstwy: `kse_staging` (widoki `stg_*`: nazwy i typy, początek kwadransa = `dtime_utc` − 15 min; seed `city_weights` z wagami GUS, test `tests/test_dbt_seed.py` pilnuje zgodności z `weather.py`), `kse_intermediate` (widoki: `int_load_hourly`, `int_weather_{forecast,actual}_poland_hourly` ze średnią ważoną tylko z godzin z 16 miastami, makro `weather_poland`), `kse_marts` (tabele: `fct_load_weather_hourly` z kalendarzem Europe/Warsaw, `fct_forecast_vs_actual_hourly` z ostatnim uruchomieniem prognozy na godzinę i błędami, `fct_forecast_daily` z dziennym MAE i biasem nami i PSE). Sandbox: tylko widoki i tabele odtwarzane w całości (bez incremental i snapshotów, bo brak DML). Testy: unikalność, braki, zakresy fizyczne (własne testy generyczne `value_between`, `unique_combination`, bez pakietów), 4 kwadranse na godzinę, brak dziur w szeregu, pokrycie pogodą, świeżość źródeł (ostrzeżenie po 2 dniach). Sprawdzone 2026-12-27: `fct_load_weather_hourly` zgodny z `features.parquet` na 21 986 wspólnych godzinach (różnice ≤ 1e-11). Model i jego cechy dalej liczy Python, dbt ich nie zastępuje.
- `Dockerfile`, `docker-compose.yml`, `.dockerignore` (od 2026-12-27): `docker compose up --build` uruchamia `forecast` w kontenerze (python:3.12-slim, torch CPU, tylko pakiety potrzebne do prognozy, wersje z `requirements.txt` przez `pip install -c`; obraz ok. 2,7 GB, trening w kontenerze ok. 1,5 min). `data/` montowany z dysku (`./data:/app/data`), instalacja `pip install -e .`, bo `config.py` szuka `data/` względem kodu. Inne polecenia: `docker compose run --rm forecast <polecenie>`. HTTPS w kontenerze działa mimo Avasta na PC (sprawdzone 2026-12-27).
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

## Aktualne wyniki CV (stan na 2026-12-02, notebook 02; pogoda = prognoza 48 h z 16 stolic województw, 19 cech, ziarno 42)

| Model | MAE [MW] | bias [MW] | foldy lepsze od PSE |
|---|---|---|---|
| PSE | 433 | −157 | – |
| **ensemble** (mlp + mlp_ratio + xgboost_ratio), wybrany | **438** | +57 | 8/14 |
| mlp_ratio | 468 | +73 | 7/14 |
| mlp | 477 | +60 | 7/14 |
| xgboost_ratio | 509 | +37 | 6/14 |
| xgboost | 520 | +113 | 2/14 |
| random_forest | 564 | +86 | 3/14 |
| random_forest_ratio | 572 | +23 | 3/14 |
| naive_week | 990 | +5 | 0/14 |

Historia zmian wyniku ensemble (szczegóły w historii gita): 458 MW (2026-11-30) → bezwładność cieplna `heating_degrees_mean_72h` (eksperyment 2026-12-01 na danych z kwietniową luką: 455 → 444; mróz < −5 °C 888 → 674; odrzucone średnie temperatury 24 h i 72 h: 459, bo szkodziły poza zimą) → progi Eurostatu → uzupełnienie luki w prognozie zachmurzenia (wróciło 164 h z kwietnia 2026, także PSE 429 → 433) → 442 MW → geografia: 16 stolic województw z wagami z GUS (2026-12-02) → 438 MW → strojenie hiperparametrów (2026-12-26) → ok. 432 MW (średnia z 3 ziaren, rozrzut ±9 MW) → uśrednianie każdego składnika po 5 ziarnach → **419 MW (±2)**.
Rozbicie 458 → 442: realna poprawa modelu to tylko bezwładność cieplna (ok. −11 MW). Reszta to zmiana zbioru oceny: przywrócone godziny po Wielkanocy były łatwe dla nas (ok. 375 MW) i trudne dla PSE (ok. 650 MW); ok. 3 MW różnicy wyszło też przy liczeniu tej samej wersji na innym komputerze (Python 3.14 na PC). Geografia: średnio −5 MW na 3 ziarnach (444,6 → 439,4), wyłącznie poza zimą.

**Strojenie hiperparametrów (2026-12-26, Optuna, 48 min: las 30 prób, XGBoost 40, sieć 25).** Na foldach strojenia: sieć (cel względny) 456 → 429, XGBoost (cel względny) 508 → 483, las 584 → 584 (ręczne ustawienia najlepsze, zostają). Nowe: XGBoost 1400 drzew, learning_rate 0,10, max_depth 5, min_child_weight 6,3, subsample 0,75, colsample 0,62; sieć 128-64, dropout 0,05, lr 0,002, weight_decay 2e-5, batch 256. Sprawdzenie ensemble na pełnej CV (14 foldów), ziarna 42 / 1 / 2: ręczne 438,1 / 440,1 / 440,0 (średnio **439,4 ±1,1**, zgodne z wcześniejszym pomiarem), strojone 427,2 / 425,2 / 442,3 (średnio **431,6 ±9,3**). Kryterium z góry (średnia poprawa > 2–3 MW) spełnione, więc strojone parametry przyjęte, ale z zastrzeżeniami: przy ziarnie 2 gorzej, rozrzut między ziarnami wzrósł z ±1 do ±9 MW, a część zysku XGBoost to szczęście ziarna 42, na którym stroiłem (XGBoost ratio: 490,9 przy ziarnie 42, ok. 508 przy 1 i 2). Na ziarnach 1 i 2 (niewidzianych przy strojeniu) poprawa ok. 6 MW. Zima 559 → 536, poza zimą 408 → 404 MW, bias +48 → +58 MW. Notebook 02 i tabela wyżej mają jeszcze liczby sprzed strojenia (ziarno 42).

**Sprawdzone 2026-12-26: prostszy ensemble bez celu względnego** (średnia `mlp` + `xgboost`, oba wprost w MW; pytanie użytkownika, dlaczego cel względny). Pełna CV, ziarna 42 / 1 / 2: z parametrami strojonymi 443,9 / 435,6 / 463,8 (średnio 447,8 ±14,5) wobec 431,6 obecnego ensemble; z ręcznymi 458,9 ±7,7 wobec 439,4. Wersja w MW jest gorsza o 16–20 MW, głównie zimą (587 wobec 536 MW) i bardziej zaniża (bias +88 wobec +58 MW). Uwaga: strojenie robiono na celu względnym, ale przewaga utrzymuje się też przy ręcznych parametrach. To porównanie zmienia naraz dwie rzeczy (cel i liczbę sieci: 2 sieci + XGBoost wobec 1 + 1), więc nie pokazuje, ile daje sam cel względny; do rozdzielenia: 1 sieć + XGBoost, obie z celem względnym. Decyzja: obecny ensemble zostaje (różnica dużo większa niż szum 2–3 MW).

**Uśrednianie po ziarnach (2026-12-26, przyjęte).** Każdy składnik ensemble uczony na 5 ziarnach i uśredniany (`N_SEEDS`, `make_ensemble` w `models.py`, razem 15 modeli; wzór: Pelekis i in. 2023 uśredniali 30 sieci). Pełna CV, parametry strojone, 3 powtórzenia z rozłącznymi zestawami ziaren (0–4, 5–9, 10–14): ensemble z 1 ziarnem 431,6 ±8,6; **z 5 ziarnami 419,1 ±1,7** (zima 502, poza zimą 397, bias +50); jedna sieć (mlp_ratio + xgboost_ratio) z 5 ziarnami 428,3 ±1,2, czyli obie sieci są potrzebne (ok. 9 MW); mlp w MW + xgboost_ratio 429,8. Pojedyncze składniki z 5 ziarnami: mlp_ratio 430,7, mlp 434,1, xgboost_ratio 496,4. PSE 433. Koszt: trening 5 razy dłuższy (CV ensemble ok. 25 min na powtórzenie).

**Szum wyniku (ważne przy porównywaniu wariantów):** ten sam model z innym ziarnem losowości daje MAE różniące się o kilka MW (odchylenie standardowe 1–3 MW; zima 6–11 MW, czyli zimowe liczby skaczą o 10–20 MW). Także drobna zmiana danych (opad różny o ≤ 0,03 mm po ponownym pobraniu z Open-Meteo) zmieniła MAE o 2,4 MW. Różnice rzędu 2–3 MW to remis; warianty porównywać na kilku ziarnach (w skrypcie eksperymentu: nadpisać `models.RANDOM_STATE` i `models.XGB_PARAMS["random_state"]`). Przy tych samych danych i ziarnie wyniki są w pełni powtarzalne.

Wnioski:
- **Poza zimą ensemble pobija PSE** (409 wobec 434 MW). W zwykłe dni jest minimalnie lepszy (418 wobec 429). Przewaga PSE to zima (546 wobec 431); styczeń 2026: 664 wobec 408 MW.
- Mróz < −5 °C (551 h): ensemble 655, mlp_ratio 673, mlp 747, xgboost_ratio 1014, random_forest_ratio 1149 MW (PSE 408), czyli sieć ekstrapoluje dużo lepiej od drzew. Bias przy mrozie: ensemble +355, sieci ok. +200, drzewa +660 … +724 MW (PSE +30).
- Dni nietypowe 1,4–2,1 razy gorsze niż PSE (mostowe 1034 wobec 484, święta 854 wobec 530, 24.12–6.01: 765 wobec 546). Kwiecień 2026 słaby (628 wobec 473 MW, Wielkanoc).
- Skażenie lagu tygodniowego (2026-12-03): zwykłe dni, dla których lag 168 h trafia w dzień nietypowy (456 h), mają MAE 831 wobec 380 MW u PSE i bias ok. +590 MW (model zaniża, bo „pamięta” niski poziom ze święta), co daje ok. +20 MW całego MAE. Lag 48 h w tej samej sytuacji kosztuje tylko ok. 1 MW (model mu mniej ufa), więc zostaje bez zmian.
- Od 8:00 do 23:00 ensemble jest na poziomie PSE albo lepszy (różnica od −32 do +8 MW, lepszy w 14 z 16 godzin). Cała strata jest w nocy i rano (0–7, ok. 20–55 MW).
- Koszt niepewności pogody: ensemble 434 MW (pogoda faktyczna) wobec 438 MW (prognoza), czyli tylko ok. 5 MW (sieć 17, XGBoost 5). Porównanie z PSE jest uczciwe.
- Permutation importance (ensemble, 4 foldy): kalendarz ok. 1430 MW, lag 168 h 670, lag 48 h 310, święta 255, temperatura 150, słońce/zachmurzenie 150, średnia 7 dni 90, bezwładność cieplna 23 (styczeń 65, lato i jesień ok. 0), wiatr i opad 25 MW (kandydat do usunięcia).
- Cel względny pomaga sieci i XGBoost (9 i 12 MW) i obniża bias drzew. Ensemble jest o 30 MW lepszy od najlepszego składnika.

## Końcowy test na holdoucie (2026-12-26, wykonany raz, model zamrożony w commicie 9fb4fac)

Protokół ustalony przed wynikiem: `python -m kse_forecast holdout`, ensemble (15 modeli, ziarna 42–46) uczony **raz** na wszystkich danych deweloperskich (do 31.08.2026), prognoza każdej godziny 1.09–25.12.2026 (2785 h, 0 braków; dane pobrane 26.12 do 25.12, część deweloperska tabeli cech bez zmian). Bez ponownego uczenia w trakcie holdoutu (w CV model uczył się od nowa co miesiąc), więc test jest ostrożny. Prognozy w `data/processed/holdout_predictions.parquet`.

| okres | ensemble MAE | PSE MAE | ensemble bias | PSE bias |
|---|---|---|---|---|
| **całość** | **408** | **403** | +260 | −186 |
| zwykłe dni (2689 h) | 399 | 398 | +266 | −202 |
| dni nietypowe (96 h) | 663 | 518 | +95 | +263 |
| 2026-09 | 301 | 370 | +217 | −197 |
| 2026-10 | 340 | 300 | +194 | −168 |
| 2026-11 | 593 | 398 | +484 | +34 |
| 2026-12 (do 25.12) | 401 | 574 | +126 | −461 |

Wnioski: na nowych danych model jest **na poziomie PSE** (408 wobec 403 MW, w zwykłe dni remis 399 wobec 398), lepszy we wrześniu i grudniu, wyraźnie gorszy w listopadzie. Wynik CV (419) się potwierdził (holdout ma inne miesiące, więc liczby nie są wprost porównywalne). Główny problem: model **systematycznie zaniża** (bias +260 MW, w listopadzie +484), a PSE zawyża. Możliwe przyczyny do sprawdzenia w wersji 2 (nie na tym holdoucie): brak ponownego uczenia przez prawie 4 miesiące, początek sezonu grzewczego. Dni nietypowe dalej słabsze niż u PSE. Do pobrania danych na PC użyto jednorazowo `truststore` (Avast; zgoda użytkownika 2026-12-26), od 2026-12-27 pakiet jest w requirements (zgoda użytkownika) i używa go `load-bq`.

## Kluczowe wnioski z EDA (notebook 01, dane deweloperskie, prognoza pogody)

- Dane kompletne: brak braków i duplikatów, doby 92/100 kwadransów to dni zmiany czasu.
- Zależność od temperatury jest liniowa przy zimnie: ok. +230 MW/°C poniżej 15 °C, aż do −10 °C (na pogodzie faktycznej 233); powyżej 21 °C ok. +290 MW/°C (tylko 57 dni roboczych). Progi to **standard Eurostatu** (link w `features.py`): grzanie 15 °C, chłodzenie 21 °C (baza Eurostatu), ciągła formuła max(0, …). **Decyzja użytkownika (2026-12-02): progów nie dopasowujemy do danych** (wyszukiwanie progów usunięte z EDA jako zbędne); EDA tylko mierzy MW/°C przy progach Eurostatu.
- Zima 2025/26 dużo mroźniejsza od 2024/25 (wg prognozy min. −17,5 °C wobec −10,9 °C; 551 wobec 79 godzin poniżej −5 °C; pogoda faktyczna: −15,0 wobec −10,3 °C, 499 wobec 94 h).
- Brak wyraźnego trendu po usunięciu wpływu temperatury.
- Dni mostowe i okres 24.12–2.01: od −9 do −22% (święto w dzień roboczy średnio −23%).
- W słoneczne letnie południa zapotrzebowanie jest niższe mimo wyższej temperatury (PV za licznikiem): na pogodzie faktycznej ok. −380 do −440 MW, na prognozie od −130 do −440 MW i mniej regularnie (prognoza źle przypisuje część dni).
- Autokorelacja: lag 168 h = 0,88, lag 48 h = 0,63, lag 336 h = 0,83.
- PSE: MAE ok. 410 MW, największy błąd w południe (ok. 630 MW), latem i w święta; systematycznie zawyża.

## Następne kroki (pomysły, w kolejności priorytetu)

Zrobione: prognozy pogody zamiast faktycznej (2026-11-28), nowe modele RF / XGBoost / sieć neuronowa (2026-11-30), bezwładność cieplna i progi Eurostatu (2026-12-01), model zapasowy prognozy pogody i EDA na prognozie z porównaniem z pogodą faktyczną (2026-12-02), geografia pogody: 16 stolic województw z wagami z GUS (2026-12-02). Zima dalej jest główną słabością (546 wobec 431 u PSE).

1. Dni nietypowe: Wielkanoc i święta ruchome, osobna korekta dla dni mostowych i świąt; kandydat z prostą intuicją: „dzień przed świętem” (np. piątek 14.08.2026 przed świętem w sobotę, jeden z najgorszych dni). Kryterium przyjęcia ustalać przed eksperymentem.
   **Odrzucone 2026-12-03: „czysty” lag 168 h** (gdy tydzień temu był dzień nietypowy, wziąć dzień sprzed 2 lub 3 tygodni). Średnie MAE z 3 ziaren (42, 1, 2): zwykły lag 439,4 (±1,1); czysty lag dla wszystkich dni 446,5 (±4,1), bo w dniach nietypowych lag z nietypowego dnia był trafną wskazówką (np. Sylwester ← Wigilia); czysty lag tylko dla zwykłych dni 436,7 (±10,1: 441,5 / 425,1 / 443,6, czyli gorzej przy 2 z 3 ziaren). W grupie docelowej błąd spadał 831 → 600 MW, ale model tracił w pozostałych godzinach i stawał się niestabilny. Kryterium z góry (poprawa > 2–3 MW szumu) niespełnione; kod nie wszedł do repo. W modelu zostają zwykłe lagi 48 h i 168 h.
2. Feature selection: ablacja grup cech w tej samej CV. **Reguła użytkownika: cecha/grupa zostaje, jeśli obniża MAE** (przy remisie rzędu kilku MW prostszy wariant; ze względu na szum porównywać na kilku ziarnach). Zacząć od wiatru i opadu.
3. ~~Strojenie hiperparametrów~~ (zrobione 2026-12-26, wyżej). Dalej: zmniejszyć rozrzut między ziarnami (każdą sieć uczyć na kilku ziarnach i uśredniać albo stroić na średniej z 2 ziaren), MLflow do śledzenia eksperymentów, ponowne uruchomienie notebooka 02.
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
