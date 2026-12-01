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
- **Open-Meteo Previous Runs** `https://previous-runs-api.open-meteo.com/v1/forecast`: archiwalne **prognozy** pogody, model przypięty `ecmwf_ifs025` (`best_match` miesza modele i zmienia się w czasie), zmienne `*_previous_day2`, czyli wartość prognozowana 48 h wcześniej (wariant ostrożny, bo prawdziwe wyprzedzenie prognozy na jutro to do ok. 40 h). Od 2024-06-14. **Na prognozie pogody trenujemy i oceniamy** (`features.parquet`). Pogoda faktyczna zostaje tylko do porównania (`features_actual_weather.parquet`). Błąd prognozy temperatury (średnia z 8 miast): MAE 0,56 °C; dla samej Warszawy 0,94 °C (24 h: 0,73, 7 dni: 2,62). Luka: brak `cloud_cover` 17–22.04.2026 (129 h wypada z tabeli).
- Folder `data/` **nie jest w gicie** (.gitignore). Odtwarza się go poleceniami `python -m kse_forecast update-data` i `python -m kse_forecast build-features`. Pierwsze pobranie trwa kilka minut (ok. 900 zapytań do PSE), kolejne dociągają tylko brakujące dni.

## Struktura repo

- `src/kse_forecast/` (pakiet instalowany przez `pip install -e .`, więc bez `sys.path.append`):
  - `config.py`: ścieżki, strefa czasowa, `HOLDOUT_START` (2026-09-01), `CV_FIRST_TEST_MONTH` (2025-07-01),
  - `pse.py`: klient PSE z ponawianiem zapytań, przyrostowe `update_load`, kontrola jakości `validate_load`,
  - `weather.py`: klient Open-Meteo, dwa źródła (`source="forecast"` z Previous Runs API, `"actual"` z archiwum), `weighted_average` (tylko godziny ze wszystkimi 8 miastami), `update_weather`,
  - `features.py`: `build_features(load, weather)`, czyli 1 wiersz = 1 godzina UTC. Lagi od 48 h wzwyż, liczone przed złączeniem z pogodą. Kalendarz w Europe/Warsaw, w tym `is_bridge_day` i `is_christmas_period` (24.12–6.01). Zestawy cech: `BASE_FEATURES` (16) i `ALL_FEATURES` (19, w tym `heating_degrees_mean_72h`: średnie stopnie grzania z 72 h, okno czasowe, NaN przy dziurze w pogodzie),
  - `validation.py`: `split_holdout`, `monthly_folds` (expanding window, 14 foldów), `fold_data`,
  - `models.py`: kandydaci (`CANDIDATES`) z interfejsem sklearn: `naive_week` (benchmark), `random_forest`, `xgboost`, `mlp`, każdy też w wariancie `_ratio` (cel `load / load_mean_7d`), oraz `ensemble` (średnia `mlp` + `mlp_ratio` + `xgboost_ratio`, wybrany model). Użytkownik świadomie wybrał tylko te trzy rodziny; LightGBM i ridge usunięte 2026-11-30 (są w historii gita),
  - `neural.py`: `EmbeddingMLPRegressor`, MLP w PyTorch z embeddingami `hour`/`dayofweek`/`month`, standaryzacja wejść i celu, strata L1, AdamW, early stopping na ostatnich 28 dniach treningu (chronologicznie), deterministyczny przy tym samym `random_state`,
  - `evaluation.py`: `metrics`, `cross_validate` (PSE dołączone jako model `pse`), `summarize`, `fold_mae`,
  - `__main__.py`: CLI `update-data`, `build-features`, `cv`.
- `tests/`: pytest (zmiana czasu, brak leakage w lagach i foldach, dni mostowe, kontrakty danych, średnia pogody, klient prognoz pogody, sieć neuronowa).
- `notebooks/`:
  - `01_eda.ipynb`: EDA, **tylko dane deweloperskie** (przed holdoutem), 11 sekcji zakończonych wnioskiem „co z tego wynika dla modelu”,
  - `02_model_selection.ipynb`: walidacja krzyżowa kandydatów, analiza błędów (miesiące, zima, dni nietypowe, godziny), koszt niepewności pogody, permutation importance grup cech, wybór modelu. Wykonanie trwa ok. 15–20 min.
- Stare notebooki (pobieranie danych, pierwszy model z jednym podziałem train/test) usunięte 2026-11-23, są w historii gita. Nieśledzony `06_train_model.ipynb` (stary pojedynczy podział, test nachodził na holdout) usunięty 2026-11-30.
- Kernel `python3` w Jupyterze na laptopie wskazuje na `ds_env`. Do uruchamiania notebooków z terminala potrzebny kernel z `.venv` (np. `python -m ipykernel install --user --name kse-venv`).

## Metodologia walidacji

- **Holdout** od 2026-09-01: nie używać w EDA ani przy wyborze modelu i cech. Ocenić na nim model **raz**, na końcu prac.
- **CV:** expanding window, foldy miesięczne 2025-07 … 2026-08 (14). Model trenowany od nowa przed każdym miesiącem na wszystkich wcześniejszych danych.
- Bias = rzeczywiste − prognoza, więc **plus znaczy, że model zaniża**.

## Aktualne wyniki CV (stan na 2026-11-30, pogoda = prognoza 48 h w treningu i teście)

| Model | MAE [MW] | bias [MW] | foldy lepsze od PSE |
|---|---|---|---|
| PSE | 429 | −152 | – |
| **ensemble** (mlp + mlp_ratio + xgboost_ratio), wybrany | **458** | +40 | 8/14 |
| mlp | 486 | +52 | 5/14 |
| mlp_ratio | 492 | +40 | 6/14 |
| xgboost_ratio | 522 | +29 | 5/14 |
| xgboost | 526 | +98 | 2/14 |
| random_forest_ratio | 577 | +24 | 3/14 |
| random_forest | 579 | +80 | 3/14 |
| naive_week | 994 | +13 | 0/14 |

(PSE 429 zamiast dawnych 433, bo z tabeli wypadło 129 h bez prognozy zachmurzenia w kwietniu 2026.)

**Aktualizacja 2026-12-01: bezwładność cieplna.** Na nowej tabeli cech (dodatkowe ok. 35 h po kwietniowej luce wypada, bo okno 72 h ma za mało danych) ensemble bez zmian ma 454,6 MW, PSE 429,6. Wyniki ensemble:

| Wariant | MAE | zima (XII–II) | poza zimą | mróz < −5 °C | foldy lepsze od PSE |
|---|---|---|---|---|---|
| bez cech cieplnych | 454,6 | 626 | 408 | 888 | 8/14 |
| **+ `heating_degrees_mean_72h`, przyjęty** | **443,7** | **551** | 415 | **674** | **9/14** |
| + średnie temperatury 24 h i 72 h oraz stopnie grzania 72 h, odrzucony | 459,3 | 581 | 426 | 715 | 6/14 |

- Średnie temperatury pomagały zimą, ale szkodziły w reszcie roku. Stopnie grzania są latem równe 0.
- Prawie cały zysk to styczeń 2026 (871 → 666 MW). W 9 z 14 miesięcy wynik jest nieco gorszy (5–20 MW, szum treningu sieci).
- Potem próg chłodzenia zmieniony z 19 na 21 °C (Eurostat): **ensemble 444,9 MW**, 9/14 foldów lepszych od PSE. To aktualny wynik modelu.
- Pozostałe modele z tabeli powyżej nie były liczone ponownie z nową cechą. Notebook 02 pokazuje jeszcze stan sprzed zmiany.

Wnioski:
- **Poza zimą ensemble pobija PSE** (409 wobec 429 MW). W zwykłe dni jest na poziomie PSE (434 wobec 425). Cała przewaga PSE to zima (639 wobec 431); styczeń 2026: 886 wobec 408 MW.
- Mróz < −5 °C (577 h): mlp 977, xgboost_ratio 1055, random_forest_ratio 1126 MW, czyli sieć ekstrapoluje lepiej od drzew. Wszystkie nadal mocno zaniżają (bias +490 … +770 MW; PSE +21).
- Dni nietypowe 1,6–2,3 razy gorsze niż PSE (mostowe 1110 wobec 484, święta 976 wobec 530, 24.12–6.01: 882 wobec 546). Kwiecień 2026 słaby (703 MW, Wielkanoc).
- Największa różnica względem PSE jest w nocy i rano (0–7, ok. 40–75 MW). Od 8:00 różnica wynosi od −7 do +37 MW.
- Koszt niepewności pogody: ensemble 443 MW (pogoda faktyczna) wobec 458 MW (prognoza), czyli tylko ok. 15 MW. Porównanie z PSE jest uczciwe.
- Permutation importance (ensemble, 4 foldy): kalendarz ok. 1300 MW, lag 168 h 680, lag 48 h 380, święta 210, temperatura 190, słońce/zachmurzenie 145, wiatr i opad tylko 26 MW (kandydat do usunięcia).
- Cel względny prawie nie zmienia MAE, ale obniża bias drzew. Ensemble jest o 28 MW lepszy od najlepszego składnika.
- Wyniki są w pełni powtarzalne (te same liczby w dwóch uruchomieniach).

## Kluczowe wnioski z EDA (notebook 01, dane deweloperskie)

- Dane kompletne: brak braków i duplikatów, doby 92/100 kwadransów to dni zmiany czasu.
- Zależność od temperatury jest liniowa przy zimnie: ok. +240 MW/°C poniżej ok. 15 °C, aż do −10 °C. Próg chłodzenia dane wskazują ok. 19 °C. Od 2026-12-01 w kodzie są **progi z Eurostatu** (link w `features.py`): grzanie 15 °C (zgodne z EDA), chłodzenie 21 °C (baza Eurostatu), ciągła formuła max(0, …). W CV 21 °C wobec 19 °C to remis (444,9 wobec 443,7 MW).
- Zima 2025/26 dużo mroźniejsza od 2024/25 (min. −15,6 °C wobec −9,8 °C; 513 wobec 87 godzin poniżej −5 °C).
- Brak wyraźnego trendu po usunięciu wpływu temperatury.
- Dni mostowe i okres 24.12–2.01: od −9 do −22% (święto w dzień roboczy średnio −23%).
- W słoneczne letnie południa zapotrzebowanie jest ok. 400 MW niższe mimo wyższej temperatury (PV za licznikiem).
- Autokorelacja: lag 168 h = 0,88, lag 48 h = 0,63, lag 336 h = 0,83.
- PSE: MAE ok. 410 MW, największy błąd w południe (ok. 630 MW), latem i w święta; systematycznie zawyża.

## Następne kroki (pomysły, w kolejności priorytetu)

Zrobione: prognozy pogody zamiast faktycznej (2026-11-28), nowe modele RF / XGBoost / sieć neuronowa (2026-11-30), bezwładność cieplna (2026-12-01, 455 → 444 MW; zima nadal 551 wobec 431 u PSE).

1. ~~Zima: bezwładność cieplna~~ (zrobione). Zima dalej jest główną słabością.
2. Dni nietypowe: Wielkanoc i święta ruchome, osobna korekta dla dni mostowych i świąt.
3. Feature selection: ablacja grup cech w tej samej CV. **Reguła użytkownika: cecha/grupa zostaje, jeśli obniża MAE** (przy remisie rzędu kilku MW prostszy wariant). Zacząć od wiatru i opadu.
4. Strojenie hiperparametrów w tej samej CV (Optuna) i MLflow.
5. Lag DST: lagi liczone w godzinach UTC w tygodniu po zmianie czasu porównują godziny przesunięte o 1 h (drobny efekt).
6. Ocena na holdoucie, potem pipeline produkcyjny (Airflow, FastAPI, GCP, Docker). W produkcji: Forecast API z tym samym modelem (`ecmwf_ifs025`), archiwizować każdą pobraną prognozę pogody. W Dockerze (Linux) instalować torch w wersji CPU (komentarz w requirements.txt).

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
