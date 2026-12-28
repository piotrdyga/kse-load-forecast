# 2. Cechy: z jakich informacji korzysta model

**Cecha** to jedna informacja, którą model dostaje o każdej godzinie, np. „która jest godzina”
albo „ile wynosiło zapotrzebowanie tydzień temu o tej porze”. Model uczy się zależności między
cechami a celem (rzeczywistym zapotrzebowaniem). Budowanie cech nazywa się **feature engineering**
i w prognozowaniu często daje więcej niż wybór algorytmu.

Tabela cech ma **1 wiersz na godzinę UTC** i 19 kolumn cech (`ALL_FEATURES` w `features.py`).
Najważniejsza zasada: **każda cecha musi być znana w chwili liczenia prognozy na jutro**, czyli
rano dnia poprzedniego. Inaczej byłby wyciek danych (rozdział 1.5).

## 2.1 Kalendarz (5 cech)

| cecha | znaczenie |
|---|---|
| `hour` | godzina doby, 0–23, czas polski |
| `dayofweek` | dzień tygodnia, 0 = poniedziałek, 6 = niedziela |
| `month` | miesiąc, 1–12 |
| `is_weekend` | 1 w sobotę i niedzielę |
| `is_holiday` | 1 w święto ustawowe (biblioteka `holidays`, kalendarz polski) |

**Dlaczego w czasie polskim:** ludzie żyją według lokalnego zegara. Praca zaczyna się o 8:00
czasu polskiego, a nie UTC, więc po zmianie czasu poranny wzrost zapotrzebowania przesuwa się
w UTC o godzinę.

Kalendarz to najważniejsza grupa (rozdział 2.6): w nocy, w weekendy i w święta zużycie jest dużo
niższe niż w dzień roboczy.

## 2.2 Dni nietypowe (2 cechy)

| cecha | znaczenie |
|---|---|
| `is_bridge_day` | dzień mostowy: dzień roboczy, który ma dzień wolny i przed sobą, i po sobie |
| `is_christmas_period` | okres 24 grudnia – 6 stycznia |

Przykład dnia mostowego: piątek po Bożym Ciele (święto w czwartek, w sobotę weekend). Wiele osób
bierze wtedy urlop, więc zapotrzebowanie jest niższe niż w zwykły piątek. EDA (analiza danych,
notebook 01) pokazała, że dni mostowe i okres świąteczny mają zapotrzebowanie niższe o 9–22%, a
święto w dzień roboczy średnio o 23%. Te cechy dodaliśmy właśnie na podstawie tej analizy.

**Uczciwie:** dni nietypowych jest w danych mało (np. kilka dni mostowych w roku), więc model
dalej myli się w nie bardziej niż PSE (rozdział 4).

## 2.3 Pogoda (8 cech)

Sześć zmiennych z prognozy pogody (temperatura, temperatura odczuwalna, nasłonecznienie,
zachmurzenie, wiatr, opad; rozdział 1.5) i dwie cechy pomocnicze:

- `heating_degrees` = max(0, 15 °C − temperatura): **o ile stopni jest zimniej niż 15 °C**.
  Powyżej 15 °C wynosi 0. Przykład: przy −5 °C wynosi 20.
- `cooling_degrees` = max(0, temperatura − 21 °C): **o ile stopni jest cieplej niż 21 °C**.

**Dlaczego takie cechy:** zależność zapotrzebowania od temperatury ma kształt litery U. Przy
zimnie rośnie (ogrzewanie), przy upale też (klimatyzacja), a pomiędzy prawie się nie zmienia.
Zwykła temperatura jako jedna liczba tego nie oddaje, a dwie cechy „ile poniżej progu” i „ile
powyżej progu” dają modelowi gotowe ramiona litery U. EDA zmierzyła, że poniżej 15 °C
zapotrzebowanie rośnie o ok. **230 MW na każdy stopień** (aż do −10 °C), a powyżej 21 °C o ok.
290 MW na stopień (ale to tylko 57 dni roboczych, więc ta liczba jest mniej pewna).

**Skąd progi 15 °C i 21 °C:** ze standardu Eurostatu dla stopniodni grzania i chłodzenia
(HDD/CDD). Eurostat ma osobny próg i bazę, a jego wzór ma skok przy progu, więc używamy ciągłej
wersji max(0, …) z jedną wartością. **Decyzja (2 grudnia 2026): progów nie dopasowujemy do
danych.** Standard ma uznane źródło, a przy krótkiej historii dopasowane progi łatwo „wygrałyby
przypadkiem”. Wcześniejsza wersja EDA szukała najlepszych progów, ale ten krok usunęliśmy.

## 2.4 Zapotrzebowanie z przeszłości (3 cechy, tzw. lagi)

| cecha | znaczenie |
|---|---|
| `load_lag_48h` | zapotrzebowanie o tej samej godzinie **2 dni wcześniej** |
| `load_lag_168h` | zapotrzebowanie o tej samej godzinie **tydzień wcześniej** |
| `load_mean_7d` | średnie zapotrzebowanie z 7 dni, kończących się 48 h wcześniej |

**Lag** (z ang. opóźnienie) to wartość celu sprzed określonego czasu. To najprostszy sposób, żeby
model „pamiętał” niedawny poziom zapotrzebowania.

**Dlaczego najkrótszy lag to 48 h, a nie 24 h:** prognozę na jutro liczymy dziś rano. Dla godziny
jutro o 20:00 wartość sprzed 24 h to dziś o 20:00, a tej jeszcze nie znamy. Wartość sprzed 48 h
(wczoraj o 20:00) już znamy. Lag 24 h byłby więc wyciekiem danych.

**Dlaczego tydzień:** zapotrzebowanie ma silny rytm tygodniowy. Korelacja z wartością sprzed
tygodnia wynosi 0,88, sprzed 2 dni 0,63, sprzed 2 tygodni 0,83 (EDA). Lag 168 h to też podstawa
**prognozy naiwnej** („tyle, co tydzień temu”), z którą porównujemy model.

**Pułapka lagu tygodniowego (sprawdzone 3 grudnia 2026):** gdy tydzień wcześniej było święto, lag
podpowiada za niski poziom. Zwykłe dni, dla których lag 168 h trafia w dzień nietypowy (456
godzin), mają średni błąd 831 MW (PSE 380 MW), a model zaniża w nich o ok. 590 MW. Kosztuje to ok.
20 MW całego średniego błędu. **Odrzucona poprawka:** „czysty lag” (gdy tydzień temu był dzień
nietypowy, weź dzień sprzed 2 lub 3 tygodni). W samej grupie błąd spadał z 831 do 600 MW, ale
model tracił w innych godzinach i stawał się niestabilny: wynik na 3 ziarnach 436,7 ±10,1 MW wobec
439,4 ±1,1, czyli gorzej przy 2 z 3 ziaren. Kryterium przyjęcia (poprawa większa niż szum)
nie zostało spełnione, więc zwykłe lagi zostały.

**Lagi liczymy przed złączeniem z pogodą**, na ciągłym szeregu godzin, i kod sprawdza, czy nie ma
dziur. Lag to przesunięcie o N wierszy, więc jedna brakująca godzina przesunęłaby wszystkie
kolejne wartości.

## 2.5 Bezwładność cieplna (1 cecha)

`heating_degrees_mean_72h`: średnia wartość `heating_degrees` z ostatnich **72 godzin**.

**Intuicja:** budynki wychładzają się powoli. Pierwszy mroźny dzień po ciepłym tygodniu kosztuje
mniej prądu niż piąty mroźny dzień z rzędu przy tej samej temperaturze, bo ściany i woda
w instalacjach są już wychłodzone.

**Wynik (eksperyment 1 grudnia 2026):** średni błąd w walidacji 455 → 444 MW, zima 626 → 551 MW,
mróz poniżej −5 °C 888 → 674 MW. **Odrzucone alternatywy:** zwykła średnia temperatura z 24 h
i 72 h (459 MW): pomagała zimą, ale szkodziła w reszcie roku. Stopnie grzania są latem równe 0,
więc ta cecha działa tylko wtedy, gdy jest zimno.

Okno jest liczone po czasie (72 h), a nie po liczbie wierszy, bo w tabeli pogody mogłaby być
dziura. Jeśli w oknie jest mniej niż połowa godzin, cecha jest pusta, a nie zgadywana. Każda
wartość pogody w oknie to prognoza wydana z wyprzedzeniem, więc nie ma wycieku danych.

## 2.6 Co najbardziej wpływa na prognozę (ważność cech)

Zmierzyliśmy to metodą **permutation importance** (ważność przez przemieszanie): bierzemy gotowy
model, losowo mieszamy wartości jednej grupy cech (np. temperaturę z różnych godzin) i patrzymy,
o ile rośnie średni błąd. Im większy wzrost, tym ważniejsza grupa. Wynik (model końcowy, 4
miesiące walidacji):

| grupa | wzrost średniego błędu [MW] |
|---|---|
| kalendarz | ok. 1430 |
| zapotrzebowanie sprzed tygodnia | ok. 670 |
| zapotrzebowanie sprzed 2 dni | ok. 310 |
| święta | ok. 255 |
| temperatura | ok. 150 |
| nasłonecznienie i zachmurzenie | ok. 150 |
| średnie zapotrzebowanie z 7 dni | ok. 90 |
| wiatr i opad | ok. 25 |
| bezwładność cieplna | ok. 23 (w styczniu ok. 65, latem i jesienią ok. 0) |

**Dlaczego temperatura wypada tak nisko**, choć wiadomo, że jest ważna: zapotrzebowanie sprzed
2 dni i tygodnia już częściowo „zawiera” pogodę z tamtych dni. Model potrzebuje temperatury
głównie do tego, żeby wiedzieć, o ile jutro będzie inaczej niż wtedy.

**Wiatr i opad** mają mały wpływ i są kandydatem do usunięcia. Reguła na przyszłość (ustalona
z góry): grupa cech zostaje, jeśli obniża średni błąd, a przy remisie wybieramy prostszy wariant.
Tego eksperymentu (tzw. ablacji) jeszcze nie zrobiliśmy.

## 2.7 Ta sama funkcja w treningu i w prognozie

Prognoza na jutro (`build_forecast_features`) korzysta z tych samych funkcji co budowa tabeli do
treningu. Test w repozytorium sprawdza, że dla tej samej godziny obie drogi dają identyczne cechy.
**Dlaczego to ważne:** częsty błąd w produkcji to „training-serving skew”, czyli cechy liczone
inaczej w treningu i w działaniu. Model dostaje wtedy dane, których nie zna, i myli się bez
widocznej przyczyny.

## Pojęcia z tego rozdziału

- **Cecha (feature):** jedna informacja wejściowa modelu.
- **Lag:** wartość celu sprzed określonego czasu.
- **Stopnie grzania / chłodzenia (HDD/CDD):** o ile temperatura jest poniżej / powyżej progu.
- **Prognoza naiwna:** najprostsza prognoza, tu „tyle, co tydzień temu”; punkt odniesienia.
- **Permutation importance:** ważność cechy mierzona wzrostem błędu po jej przemieszaniu.
- **Ablacja:** sprawdzenie modelu bez jednej grupy cech, żeby zobaczyć, czy jest potrzebna.
- **Training-serving skew:** różnica między cechami w treningu i w działaniu modelu.
