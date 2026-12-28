# 1. Dane

Ten rozdział opisuje, co dokładnie prognozujemy, skąd bierzemy dane, w jakiej postaci przychodzą,
jakie mają pułapki i jak pilnujemy, żeby model nie uczył się na złych danych.

## 1.1 Co prognozujemy

**Zapotrzebowanie na moc w Krajowym Systemie Elektroenergetycznym (KSE)**, czyli ile mocy
elektrownie w Polsce muszą dostarczać do sieci w danej chwili. Prognozujemy **24 wartości na
jutro**, po jednej na każdą godzinę doby, w megawatach (MW).

Dwie jednostki, które łatwo pomylić:

- **Moc (MW)** mówi, ile prądu płynie w danej chwili. Przykład: we wtorek 3 lutego 2026 o 9:00
  zapotrzebowanie wyniosło 27 604 MW, najwięcej w całej historii naszych danych z lutego.
- **Energia (MWh, GWh)** mówi, ile prądu zużyto przez jakiś czas. Energia = moc × czas. Godzina
  ze średnią mocą 20 000 MW to 20 000 MWh energii. Cała doba to suma 24 godzin, np. prognoza na
  29 grudnia 2026: 441,3 GWh (1 GWh = 1000 MWh).

Dlatego moc z kwadransów **uśredniamy** (ile średnio płynęło w tej godzinie), a energię
**sumujemy** (ile razem zużyto).

Typowe wartości: zwykle od ok. 12 000 MW do ok. 25 500 MW (99% godzin). Najniższa godzina
w danych to 10 596 MW (Poniedziałek Wielkanocny 2025, 5:00 rano), najwyższa 27 604 MW (mroźny
3 lutego 2026, 9:00). W dzień roboczy w grudniu szczyt wypada średnio koło 16:00, a minimum
koło 2:00 w nocy.

Model **nie prognozuje pogody ani cen prądu**. Pogodę bierze z gotowej prognozy (rozdział 1.4),
a ceny w ogóle go nie interesują.

**Punkt odniesienia** to oficjalna prognoza PSE (Polskie Sieci Elektroenergetyczne, operator
systemu przesyłowego). Cały projekt sprowadza się do pytania: czy da się prognozować tak dobrze
jak PSE, mając tylko publiczne dane.

## 1.2 Dane o zapotrzebowaniu: API PSE

**Źródło:** publiczne API raportów PSE, raport `kse-load`
(`https://api.raporty.pse.pl/api/kse-load`). Nie wymaga klucza ani rejestracji. API to sposób, w
jaki program pobiera dane z innego serwisu: wysyłamy zapytanie przez internet, dostajemy tabelę
w formacie JSON.

**Co przychodzi:** jeden wiersz na każde **15 minut** (kwadrans), czyli 96 wierszy na dobę.
Najważniejsze kolumny:

| kolumna | znaczenie |
|---|---|
| `load_actual` | rzeczywiste zapotrzebowanie [MW]: to prognozujemy (nasz „cel”) |
| `load_fcst` | prognoza PSE [MW]: tylko do porównania |
| `dtime`, `dtime_utc` | znacznik czasu, czas polski i UTC |
| `business_date` | doba, do której należy kwadrans |

**Pułapka 1: znacznik czasu to koniec kwadransa.** Wiersz z `dtime_utc` = 10:15 opisuje kwadrans
10:00–10:15, a nie 10:15–10:30. Gdybyśmy to przeoczyli, cała tabela byłaby przesunięta o 15 minut.
W kodzie cofamy każdy znacznik o 15 minut, żeby mieć początek kwadransa (`features.py`, funkcja
`hourly_load`).

**Pułapka 2: dni zmiany czasu.** Doba z przestawieniem zegarków na czas letni (marzec) ma 23
godziny, czyli 92 kwadranse, a doba z powrotem na czas zimowy (październik) ma 25 godzin, czyli
100 kwadransów. To nie jest błąd danych. Dlatego wszystkie obliczenia robimy na zegarze **UTC**,
który się nie przestawia (każda godzina UTC ma dokładnie 4 kwadranse), a czasu polskiego używamy
tylko do kalendarza (godzina doby, dzień tygodnia, święta) i do pokazania wyników.

**Pułapka 3: dane dopiero od 14 czerwca 2024.** Wcześniejszych danych w tym raporcie API nie ma.
To oznacza krótką historię: dwie zimy (2024/25 i 2025/26), z czego tylko druga była naprawdę
mroźna. Ma to duże skutki dla modelu (rozdział 3 i 10).

**Pułapka 4: ostatnie dni mogą się jeszcze zmienić.** PSE potrafi poprawiać świeże dane. Przy
każdej aktualizacji pobieramy ponownie **3 ostatnie dni** (`REFETCH_DAYS` w `pse.py`), a nie tylko
brakujące.

**Pułapka 5: wczorajsza doba o północy bywa niepełna.** Tuż po północy ostatni kwadrans
wczorajszej doby bywa jeszcze pusty. Dlatego prognozę liczymy rano (o 10:00), a nie o północy.

**Prognoza PSE (`load_fcst`) nigdy nie jest cechą modelu.** Byłoby to „ściąganie”: model nauczyłby
się powtarzać PSE, a my chcemy sprawdzić, czy umiemy prognozować samodzielnie. PSE publikuje swoją
prognozę na jutro około 9:00 dnia poprzedniego.

**Pobieranie przyrostowe.** Pierwsze pobranie całej historii to ok. 900 zapytań (jedno na dobę),
trwa kilka minut. Kolejne dociągają tylko brakujące dni. Przy chwilowych błędach serwera zapytanie
jest ponawiane do 5 razy z rosnącym odstępem.

## 1.3 Kontrola jakości danych (kontrakt danych)

Zanim dane trafią dalej, funkcja `validate_load` sprawdza:

- czy nie ma zdublowanych znaczników czasu,
- czy nie ma pustych wartości zapotrzebowania i prognozy PSE,
- czy nie brakuje żadnej doby,
- czy każda doba ma 96 kwadransów (albo 92 / 100 w dni zmiany czasu).

Jeśli coś się nie zgadza, **cały proces się zatrzymuje** z opisem problemu.

**Dlaczego zatrzymanie, a nie naprawa po cichu:** model uczony na danych z dziurą albo z
podwójnymi wierszami dałby gorszą prognozę, a nikt by tego nie zauważył. Zatrzymanie jest widoczne
od razu, a dzień bez nowej prognozy jest mniej szkodliwy niż prognoza z błędnych danych. To samo
podejście stosuje się w firmach i nazywa „kontraktem danych”: umową, jak dane mają wyglądać.

W całej historii danych nie znaleźliśmy braków ani duplikatów. Wszystkie doby z 92 lub 100
kwadransami to dni zmiany czasu.

## 1.4 Kwadranse zamieniamy na godziny

Prognozujemy godziny, więc 4 kwadranse jednej godziny UTC uśredniamy (średnia moc w tej godzinie).
Dalej w projekcie **1 wiersz = 1 godzina UTC**.

Dlaczego godziny, a nie kwadranse: porównanie z PSE i strona pokazują godziny, a prognoza
kwadransowa miałaby 4 razy więcej wartości przy podobnej treści. Szczegóły w obrębie godziny nie
były celem projektu.

## 1.5 Pogoda: Open-Meteo i trzy rodzaje danych

Pogoda bardzo zmienia zapotrzebowanie: zimą ogrzewanie (pompy ciepła, grzejniki elektryczne),
latem klimatyzacja, a w słoneczne dni panele fotowoltaiczne na dachach, które produkują prąd na
miejscu, więc z sieci płynie mniej.

**Źródło:** Open-Meteo, darmowy serwis z danymi pogodowymi (licencja CC BY 4.0). Pobieramy
6 zmiennych co godzinę:

| zmienna | znaczenie | po co modelowi |
|---|---|---|
| `temperature_2m` | temperatura powietrza [°C] | ogrzewanie i klimatyzacja |
| `apparent_temperature` | temperatura odczuwalna [°C] | uwzględnia wiatr i wilgotność |
| `shortwave_radiation` | nasłonecznienie [W/m²] | fotowoltaika, oświetlenie |
| `cloud_cover` | zachmurzenie [%] | j.w. |
| `wind_speed_10m` | wiatr [km/h] | wychładzanie budynków |
| `precipitation` | opad [mm] | słaby wpływ, zostawiony do sprawdzenia |

### Najważniejsza decyzja: uczymy na prognozie pogody, a nie na prawdziwej pogodzie

Open-Meteo daje trzy rodzaje danych:

1. **Pogoda faktyczna** (archiwum): co naprawdę było.
2. **Archiwalne prognozy pogody** (Previous Runs API): co model pogodowy przewidywał na daną
   godzinę z wyprzedzeniem, np. 2 dni wcześniej.
3. **Najnowsza prognoza** (Forecast API): prognoza na dziś i jutro, używana w codziennym działaniu.

**Na czym uczymy i oceniamy model: na archiwalnych prognozach (2).** Powód: w chwili liczenia
prognozy na jutro prawdziwej pogody na jutro nikt nie zna, znamy tylko jej prognozę. Gdyby model
uczył się na pogodzie faktycznej, w testach dostawałby informację, której w praktyce nigdy nie
będzie miał, i wyglądałby lepiej, niż jest naprawdę. Takie „podglądanie przyszłości” nazywa się
**data leakage** (wyciek danych) i jest jednym z najczęstszych błędów w prognozowaniu.

Ile to kosztuje: walidacja na pogodzie faktycznej dała średni błąd ok. 434 MW, a na prognozie
pogody ok. 438 MW, czyli prawdziwa niepewność pogody kosztuje tylko ok. 5 MW (sieć neuronowa
traci ok. 17 MW, XGBoost ok. 5 MW). Dzięki temu porównanie z PSE jest uczciwe, bo PSE też zna
tylko prognozę pogody.

**Odrzucona alternatywa:** uczyć na pogodzie faktycznej, a w produkcji podawać prognozę. Wynik
w testach byłby optymistyczny, a model nauczyłby się ufać pogodzie bardziej, niż powinien.

### Jak daleko w przód: 48 godzin

Bierzemy wartość przewidzianą **48 godzin wcześniej** (`previous_day2`). Prognozę na jutro robimy
dziś rano, więc dla późnych godzin jutra prawdziwe wyprzedzenie to ok. 40 godzin, a dla wczesnych
ok. 14–20. 48 h to wariant ostrożny: nieco gorsza pogoda niż w rzeczywistości, więc wynik testu
raczej nie jest zawyżony. Wariant 24 h dawałby modelowi lepszą pogodę, niż będzie miał naprawdę.

### Przypięty model pogodowy: ECMWF

Prognozy pogody liczą różne ośrodki. Domyślne ustawienie Open-Meteo („best match”) samo wybiera i
miesza modele, a jego wybór zmienia się w czasie (sprawdzone: w 2024 r. był to ECMWF, w 2025 r. już
nie). Dla modelu oznaczałoby to, że te same liczby w różnych latach znaczą coś trochę innego.
Dlatego przypinamy jeden model: **ECMWF IFS 0,25°** (`ecmwf_ifs025`), europejski ośrodek prognoz
średnioterminowych. Ma archiwum prognoz od początku danych PSE i jest dostępny także w zwykłej
prognozie na jutro.

**Model zapasowy.** W archiwum brakowało zachmurzenia z ECMWF 0,25° w dniach 17–22 kwietnia 2026
(129 godzin we wszystkich miastach). Uzupełnia je ten sam ECMWF w wyższej rozdzielczości (9 km,
`ecmwf_ifs`), też z wyprzedzeniem 48 h. Sprawdzone na Warszawie (luty–kwiecień 2026): zgodność z
modelem głównym 0,76 (korelacja), błąd wobec faktycznego zachmurzenia 21,7 pp, czyli punktu
procentowego (model główny 24,0 pp). Odrzucona alternatywa: łatać dziury pogodą faktyczną. To
byłby znowu wyciek danych.

### Jak dokładna jest prognoza pogody

Średni błąd prognozy temperatury (średnia z 16 miast, dane do 31.08.2026):

- cały rok: 0,53 °C, zima: 0,61 °C,
- przy mrozie poniżej −5 °C: ok. 0,9 °C, a prognoza jest wtedy średnio ok. 0,6 °C za zimna,
- dla samej Warszawy: 0,94 °C (prognoza na 24 h: 0,73 °C, na 7 dni: 2,62 °C).

Średnia z wielu miast jest dokładniejsza niż jedno miasto, bo błędy w różnych miejscach częściowo
się znoszą. Najsłabiej prognozowane jest zachmurzenie (korelacja z rzeczywistym 0,81, prognoza
zaniża je średnio o ok. 11 pp).

## 1.6 Pogoda dla całej Polski: 16 miast z wagami

Model potrzebuje jednej liczby na godzinę, np. jednej temperatury „dla Polski”. Liczymy ją jako
**średnią ważoną z 16 stolic województw** (gdy stolice są dwie, większe miasto: Bydgoszcz, Zielona
Góra).

**Waga = zużycie prądu w województwie bez sektora energetycznego** (dane GUS, Bank Danych
Lokalnych, rok 2025). Sektor energetyczny to elektrownie (głównie ich potrzeby własne) i górnictwo.
Wyłączamy go, bo pracuje w trybie ciągłym, a jego zużycie zależy od zapotrzebowania całego kraju,
a nie od pogody w regionie, w którym stoi. Gdybyśmy go zostawili, pogoda na Śląsku (kopalnie) czy
w łódzkim (elektrownia Bełchatów) liczyłaby się więcej, niż naprawdę wpływa na zapotrzebowanie.
Samo zużycie elektrowni i kopalń nadal jest w prognozowanym zapotrzebowaniu, tylko nie podbija
wagi pogody.

Największe wagi: Warszawa 17,6%, Katowice 14,1%, Kraków 8,7%, Poznań 8,6%, Wrocław 8,5%.
Najmniejsze: Zielona Góra i Olsztyn po 2,6%, Białystok 2,3%.

**Jak to wybraliśmy (eksperyment z 2 grudnia 2026, średni błąd w walidacji):**

| wariant | średni błąd [MW] |
|---|---|
| 8 największych miast, waga = ludność miasta (pierwsza wersja) | 442,2 |
| 16 stolic, waga = ludność województwa | 438,8 |
| 16 stolic, waga = zużycie prądu ogółem | 439,0 |
| 16 stolic, waga = zużycie bez sektora energetycznego (wybrany) | 435,7 |

Sprawdzenie wybranego wariantu na 3 różnych ziarnach losowości: 439,4 wobec 444,6 MW dla 8 miast,
lepszy przy każdym ziarnie. Zysk jest poza zimą (ok. 9 MW), a zimą różnica mieści się w szumie.
Co to jest szum i ziarno losowości, wyjaśnia rozdział 4.

**Godzina bez kompletu miast jest pomijana.** Gdyby brakowało np. Warszawy, średnia z pozostałych
15 miast po cichu zmieniłaby znaczenie (inne wagi). Lepiej taką godzinę pominąć i to zauważyć.
W gotowej tabeli cech nie brakuje żadnej godziny.

Wagi warto aktualizować raz w roku, po nowej publikacji GUS. Zmieniają się powoli.

**Świadomie nie sprawdzone:** wagi tylko z gospodarstw domowych i usług. Mogłyby być trafniejsze,
ale przy krótkiej historii łatwo „dopasować wagi do testu”, czyli wybrać wariant, który wygrał
przypadkiem.

## 1.7 Gdzie leżą dane

- **Na komputerze:** folder `data/` (nie jest w repozytorium, bo to duże pliki, które da się
  odtworzyć poleceniami `python -m kse_forecast update-data` i `build-features`). Format parquet:
  kolumnowy, skompresowany, szybki do czytania.
- **W chmurze:** prywatny bucket Google Cloud Storage. Od 27 grudnia 2026 to on jest źródłem
  prawdy dla danych i historii prognoz, bo codzienny przebieg działa w chmurze.
- **W BigQuery (baza danych w chmurze):** zbiór `kse_raw` z tabelami 1:1 z plikami:
  `pse_load` (kwadranse PSE), `weather_forecast_cities` i `weather_actual_cities` (pogoda dla
  każdego miasta), `forecasts` (wszystkie nasze prognozy). Z nich dbt buduje tabele, z których
  czyta strona (rozdział 7).

## Pojęcia z tego rozdziału

- **KSE:** Krajowy System Elektroenergetyczny, cała sieć elektroenergetyczna w Polsce.
- **PSE:** Polskie Sieci Elektroenergetyczne, operator sieci przesyłowej; publikuje dane i
  własną prognozę.
- **MW / MWh / GWh:** moc / energia (moc × czas) / tysiąc MWh.
- **API:** sposób pobierania danych przez program z innego serwisu.
- **UTC:** uniwersalny czas, bez zmiany na letni i zimowy.
- **Kontrakt danych:** zestaw warunków, które dane muszą spełniać, zanim pójdą dalej.
- **Data leakage (wyciek danych):** użycie w modelu informacji, której w chwili prognozy nie
  byłoby. Daje zbyt dobre wyniki w testach.
- **ECMWF:** Europejskie Centrum Prognoz Średnioterminowych, autor modelu pogodowego, którego
  prognozy bierzemy.
- **Średnia ważona:** średnia, w której jedne wartości liczą się bardziej niż inne (tu: miasta
  z większym zużyciem prądu).
