# 7. Warstwa danych i narzędzia

Ten rozdział opisuje narzędzia inżynierii danych w projekcie: BigQuery, dbt, Docker, Airflow,
MLflow i GitHub Actions. Przy każdym: po co jest, jak go używamy i dlaczego tak.

## 7.1 BigQuery: hurtownia danych

**BigQuery** to baza danych Google do analiz (hurtownia danych): przechowuje tabele i odpowiada na
zapytania SQL, a płaci się za ilość przeczytanych danych. Nasze dane są małe (setki tysięcy
wierszy), więc zapytania mieszczą się w darmowych limitach.

**Warstwa surowa `kse_raw`** (polecenie `load-bq`, plik `bq.py`): cztery tabele **1:1 z plikami**
(kwadranse PSE, prognozy pogody dla miast, pogoda faktyczna dla miast, wszystkie nasze prognozy),
plus kolumna `_loaded_at` z czasem ładowania. Każde ładowanie usuwa i tworzy tabelę od nowa (pełne
odświeżenie).

**Dlaczego pełne odświeżenie, a nie dopisywanie:** dane są małe (ładowanie trwa sekundy), a pełne
odświeżenie jest odporne na powtórzenia i poprawki PSE z ostatnich dni. Dopisywanie wymagałoby
pilnowania duplikatów. Projekt zaczynał w darmowym trybie sandbox BigQuery, który nie pozwalał na
zmiany wierszy (DML), i ta prostota została.

## 7.2 dbt: transformacje w SQL z testami

**dbt** (data build tool) to narzędzie, w którym każdą tabelę opisuje się jednym plikiem SQL
(`SELECT …`), a dbt sam ustala kolejność budowy, tworzy tabele i uruchamia testy. Dzięki temu
transformacje są w repozytorium, mają historię zmian i testy, tak jak zwykły kod.

**Warstwy** (od surowych danych do gotowych tabel):

| warstwa | zbiór w BigQuery | co robi | przykład |
|---|---|---|---|
| staging | `kse_staging` (widoki) | nazwy, typy, początek kwadransa = koniec − 15 min | `stg_pse__load_15min` |
| intermediate | `kse_intermediate` (widoki) | kwadranse → godziny, pogoda dla Polski (średnia ważona z kompletu 16 miast) | `int_load_hourly` |
| marts | `kse_marts` (tabele) | gotowe tabele dla strony i asystenta | `fct_forecast_daily` |
| monitoring | `kse_monitoring` (tabele) | nadzór nad modelem (rozdział 8) | `mon_model_health` |

Najważniejsze tabele dla strony:

- `fct_load_weather_hourly`: zapotrzebowanie, prognoza PSE i pogoda na każdą godzinę, z
  kalendarzem w czasie polskim,
- `fct_forecast_vs_actual_hourly`: nasza prognoza (z **ostatniego** uruchomienia dla danej
  godziny), prognoza PSE, rzeczywistość i błędy,
- `fct_forecast_daily`: dzienne MAE i bias nasze i PSE.

**Wagi miast** są w dbt jako **seed** (mała tabela z pliku CSV w repozytorium). Test w Pythonie
pilnuje, żeby były identyczne z wagami w `weather.py`.

**Testy danych** (ok. 60, uruchamiane przy każdym `dbt build`): unikalność kluczy, brak pustych
wartości, zakresy fizyczne (np. zapotrzebowanie między sensownymi granicami), 4 kwadranse na
godzinę, brak dziur w szeregu, pokrycie pogodą, świeżość źródeł (ostrzeżenie, gdy dane są starsze
niż 2 dni). Własne testy generyczne (`value_between`, `unique_combination`) bez zewnętrznych
pakietów.

**Sprawdzone:** tabela `fct_load_weather_hourly` z dbt zgadza się z tabelą cech z Pythona na
21 986 wspólnych godzinach (różnice ≤ 0,00000000001).

**Czego dbt nie robi:** cech modelu i samego modelu. Liczy je Python, bo tak były walidowane.
Przepisanie ich na SQL groziłoby różnicami między treningiem a produkcją.

## 7.3 Docker: ten sam program wszędzie

**Docker** pakuje program razem z systemem i bibliotekami w **obraz**, z którego uruchamia się
**kontener**. Ten sam obraz działa tak samo na komputerze i w chmurze.

W projekcie (`docker-compose.yml`):

- `forecast`: prognoza w kontenerze (`docker compose run --rm forecast`), PyTorch w wersji na
  procesor, bo karta graficzna nie jest potrzebna przy tak małej sieci,
- `dbt`: dbt uruchamiany tylko w kontenerze (`docker compose run --rm dbt build`),
- Airflow i MLflow (niżej), strona (`web`).

Folder `data/` jest montowany z dysku do kontenera, więc kontener widzi te same pliki. Logowanie do
Google przez plik poświadczeń montowany tylko do odczytu w chwili uruchomienia, nigdy w obrazie.
Wersje bibliotek są przypięte (`requirements.txt`), więc obraz zbudowany za rok będzie taki sam.

## 7.4 Airflow: harmonogram zadań (lokalnie, wstrzymany)

**Apache Airflow** to popularne narzędzie do harmonogramu i łańcuchów zadań. Zadania opisuje
**DAG** (graf zadań: co po czym).

Nasz DAG `kse_daily_forecast`: codziennie 10:00, cztery kroki `update_data` → `forecast` →
`load_bq` → `dbt_build`, 2 ponowienia co 15 minut, bez nadrabiania pominiętych dni. Działa
w Dockerze (Airflow 3, baza PostgreSQL, interfejs na `localhost:8080`).

Decyzje:

- **Bez dostępu Airflow do Dockera** (DockerOperator dawałby mu pełną kontrolę nad Dockerem na
  komputerze). Zamiast tego obraz Airflow ma dwa osobne środowiska Pythona (pakiet i dbt) i
  uruchamia ich polecenia.
- **Wstrzymany od 27 grudnia 2026**, bo to samo robi Cloud Run (rozdział 6). Dwa źródła
  nadpisywałyby sobie prognozy. Kod zostaje jako działający przykład orkiestracji.

## 7.5 MLflow: dziennik eksperymentów

**MLflow** zapisuje przebiegi uczenia modeli: ustawienia, wyniki, pliki. Dzięki temu po miesiącu
wiadomo, który wariant dał jaki wynik.

Serwer MLflow działa lokalnie w Dockerze (`localhost:5000`). Zapisywane są trzy rodzaje
przebiegów:

- `cv`: walidacja krzyżowa (ustawienia, MAE, bias, MAE każdego miesiąca, prognozy),
- `daily_forecast`: każda lokalna prognoza na jutro, z nauczonym modelem,
- `imported_history`: wcześniejsze wyniki przepisane z dokumentacji (oznaczone jako import, nie
  nowe obliczenia).

**MLflow jest opcjonalny:** jeśli serwer nie działa albo biblioteki nie ma (np. w chmurze),
program pisze ostrzeżenie i liczy dalej. Prognoza w kontenerze z MLflow i bez niego jest
identyczna (sprawdzone na 24 z 24 godzin).

## 7.6 GitHub Actions: automatyczne sprawdzanie kodu

Przy każdym wysłaniu kodu do repozytorium GitHub Actions uruchamia **ruff** (sprawdzanie stylu
i typowych błędów) i **pytest** (testy) na Pythonie 3.12 i 3.14. Testy pilnują m.in.: zmiany
czasu, braku wycieku danych w lagach i w walidacji, dni mostowych, kontraktu danych, średniej
pogody, zgodności cech w treningu i prognozie, sieci neuronowej, strony i asystenta.

## Pojęcia z tego rozdziału

- **Hurtownia danych:** baza danych do analiz na dużych tabelach.
- **dbt, model dbt, seed:** narzędzie do transformacji w SQL; jeden plik SQL = jedna tabela lub
  widok; mała tabela z pliku CSV.
- **Widok (view):** zapisane zapytanie, liczone przy każdym odczycie; **tabela** jest zapisana
  na dysku.
- **Staging / intermediate / marts:** warstwy od surowych danych do tabel dla użytkownika.
- **DAG:** graf zadań w Airflow.
- **CI (ciągła integracja):** automatyczne testy przy każdej zmianie kodu.
