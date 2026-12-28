# 3. Modele

Ten rozdział opisuje, jakie modele sprawdziliśmy, jak działają (prostymi słowami), dlaczego
końcowa prognoza to średnia z kilku modeli i jak dobraliśmy ich ustawienia.

**Model** to program, który na podstawie przykładów z przeszłości (cechy + prawdziwe
zapotrzebowanie) uczy się zależności i potem przewiduje zapotrzebowanie dla nowych godzin.
Uczenie nazywa się też **treningiem**.

## 3.1 Kandydaci

Wszyscy kandydaci dostają te same 19 cech i mają ten sam interfejs (`fit` do uczenia, `predict`
do prognozy, jak w bibliotece scikit-learn), więc walidacja traktuje ich jednakowo.

| model | jak działa | wynik w walidacji [MW] |
|---|---|---|
| prognoza naiwna | „tyle, co tydzień temu o tej godzinie” | 990 |
| las losowy | setki niezależnych drzew decyzyjnych, wynik to ich średnia | 564 |
| XGBoost | drzewa budowane po kolei, każde poprawia błędy poprzednich | 520 |
| sieć neuronowa (MLP) | warstwy prostych obliczeń, uczone spadkiem gradientu | 477 |
| **średnia trzech modeli (wybrany)** | sieć (dwa warianty) + XGBoost | **438** (po dalszych ulepszeniach 419) |
| PSE | oficjalna prognoza | 433 |

Liczby z walidacji z 2 grudnia 2026, ziarno 42 (wyjaśnienie w rozdziale 4). Średni błąd to MAE:
o ile megawatów średnio myli się prognoza w jednej godzinie.

**Drzewo decyzyjne** to seria pytań tak/nie, np. „czy jest weekend?”, „czy temperatura < 2 °C?”,
na końcu której jest prognoza. Jedno drzewo jest słabe, ale wiele drzew razem jest mocne.

**Las losowy** (bagging): każde drzewo uczy się na losowej części danych i losowej części cech,
więc drzewa różnią się od siebie, a średnia ich odpowiedzi jest stabilna.

**XGBoost** (boosting): pierwsze drzewo robi prostą prognozę, drugie uczy się poprawiać jego
błędy, trzecie błędy dwóch pierwszych i tak dalej, do 1400 drzew. Ustawiony tak, żeby minimalizował
błąd bezwzględny, czyli dokładnie naszą miarę (MAE).

**Sieć neuronowa (MLP, perceptron wielowarstwowy):** wejścia przechodzą przez dwie warstwy
ukryte (128 i 64 „neuronów”), z których każda liczy ważone sumy i prostą nieliniowość. Wagi są
dobierane tak, żeby błąd na danych treningowych był jak najmniejszy.

**Odrzucone wcześniej:** LightGBM i regresja liniowa (ridge). Usunięte 30 listopada 2026, bo nie
wnosiły nic ponad trzy wybrane rodziny. Są w historii repozytorium. Większych sieci (LSTM,
transformery, N-BEATS) nie testowaliśmy (rozdział 3.4).

## 3.2 Jak zbudowana jest sieć

- **Embeddingi kalendarza.** Godzina, dzień tygodnia i miesiąc to kategorie, a nie liczby:
  godzina 23 nie jest „23 razy większa” od godziny 1, a 23:00 sąsiaduje z 0:00. Każda kategoria
  dostaje więc wyuczony wektor kilku liczb (embedding): godzina 4 liczby, dzień tygodnia 3,
  miesiąc 4. Sieć sama odkrywa, które godziny czy miesiące są do siebie podobne. Pomysł z pracy
  Guo i Berkhahn (2016).
- **Standaryzacja wejść.** Każda cecha liczbowa jest przeliczana na skalę „średnia 0, odchylenie
  1”. Bez tego zapotrzebowanie (ok. 20 000) zagłuszyłoby zachmurzenie (0–100).
- **Funkcja straty L1**, czyli sieć minimalizuje błąd bezwzględny, tak jak nasza miara.
- **Optymalizator AdamW**, dropout 0,05 (losowe wyłączanie części neuronów w treningu, chroni
  przed uczeniem się na pamięć), paczki po 256 przykładów.
- **Early stopping (wczesne zatrzymanie):** ostatnie 28 dni danych treningowych są odkładane do
  sprawdzania. Gdy przez 15 epok (przejść przez dane) błąd na nich nie spada, trening się kończy
  (najwyżej 200 epok). Te 28 dni to najnowsze dni treningu, a nie losowe, bo w szeregach
  czasowych sprawdzamy zawsze na przyszłości.
- **Powtarzalność:** przy tym samym ziarnie losowości wynik jest identyczny.

## 3.3 Cel względny: prognoza „o ile procent inaczej niż ostatnio”

Model może prognozować zapotrzebowanie wprost w MW albo **względem średniej z ostatnich 7 dni**:
`zapotrzebowanie / load_mean_7d`. Przykład: średnia z tygodnia to 20 000 MW, a model mówi 1,08,
więc prognoza to 21 600 MW.

**Dlaczego to pomaga:** drzewa decyzyjne nie umieją wyjść poza zakres wartości z treningu. Jeśli
ogólny poziom zapotrzebowania wzrośnie (np. silny mróz), drzewo w MW utknie na najwyższej
wartości, jaką widziało. W wersji względnej uczy się proporcji, które są podobne w różnych
okresach. W walidacji cel względny poprawił sieć o ok. 9 MW, XGBoost o ok. 12 MW i zmniejszył
systematyczne zaniżanie drzew.

**Sprawdzone 26 grudnia 2026:** prostsza średnia bez celu względnego (sieć + XGBoost, oba w MW)
dała średnio 447,8 ±14,5 MW wobec 431,6 MW dla wybranego modelu, głównie przez zimę (587 wobec
536 MW). Uwaga: to porównanie zmieniało naraz cel i liczbę sieci, więc nie pokazuje, ile daje sam
cel względny.

## 3.4 Wybrany model: średnia z trzech modeli i z pięciu ziaren

Końcowa prognoza to średnia z:

1. sieci neuronowej z celem w MW,
2. sieci neuronowej z celem względnym,
3. XGBoost z celem względnym.

Taka średnia kilku modeli nazywa się **ensemble** (zespół). **Dlaczego działa:** sieć i XGBoost
mylą się w różnych miejscach (np. sieć lepiej radzi sobie z mrozem, XGBoost jesienią), więc
uśrednienie częściowo znosi ich błędy. Ensemble jest ok. 30 MW lepszy od najlepszego składnika.

**Pięć ziaren losowości.** Ziarno (seed) to liczba, od której zaczyna się losowanie, np.
początkowych wag sieci. Pojedyncza sieć z innym ziarnem daje trochę inne prognozy: średni błąd
całej walidacji skakał od 425 do 442 MW. Dlatego każdy z trzech składników uczymy na 5 ziarnach
(42–46) i uśredniamy, razem **15 modeli**. Wynik (26 grudnia 2026, 3 powtórzenia na rozłącznych
ziarnach):

| wariant | średni błąd [MW] |
|---|---|
| ensemble, 1 ziarno | 431,6 ±8,6 |
| **ensemble, 5 ziaren (wybrany)** | **419,1 ±1,7** |
| tylko jedna sieć (względna) + XGBoost, 5 ziaren | 428,3 ±1,2 |

Czyli obie sieci są potrzebne (ok. 9 MW), a uśrednianie po ziarnach daje i lepszy wynik, i dużo
mniejszy rozrzut. Wzorem była praca Pelekis i in. (2023), gdzie uśredniano 30 sieci. Koszt:
trening 5 razy dłuższy (walidacja ok. 25 min, jedna prognoza na jutro ok. 2–4 min).

**Dlaczego prosta sieć, a nie LSTM czy transformer:** dane to ok. 2,5 roku godzin (ok. 20 000
wierszy), mało dla dużej sieci. Historia wchodzi już przez lagi, więc sieć rekurencyjna nie musi
jej „pamiętać”. W pracy Pelekis i in. (2023) o prognozie zapotrzebowania Portugalii prosta sieć
MLP zajęła 2. miejsce na 5 sieci, przed LSTM i transformerem, a uczyła się wielokrotnie szybciej.
Tych większych sieci w tym projekcie nie testowaliśmy, więc nie twierdzimy, że byłyby gorsze.

## 3.5 Strojenie hiperparametrów

**Hiperparametr** to ustawienie modelu, którego model nie uczy się sam, np. liczba drzew,
szybkość uczenia, liczba neuronów. Dobranie ich to **strojenie**.

Użyliśmy biblioteki **Optuna** (algorytm TPE: kolejne próby wybiera tam, gdzie poprzednie dawały
dobre wyniki; MedianPruner: przerywa próbę, która po kilku miesiącach jest gorsza od mediany).
Strojenie odbywało się na co drugim miesiącu walidacji (7 z 14), żeby było szybsze, a pierwsza
próba to zawsze ręczne ustawienia. 48 minut na komputerze (las 30 prób, XGBoost 40, sieć 25).

| model | ręczne ustawienia | po strojeniu |
|---|---|---|
| sieć (cel względny) | 456 MW | 429 MW |
| XGBoost (cel względny) | 508 MW | 483 MW |
| las losowy | 584 MW | 584 MW (ręczne zostały) |

Najważniejsze nowe ustawienia: XGBoost 1400 drzew, szybkość uczenia 0,10, głębokość 5; sieć 128-64,
dropout 0,05, szybkość uczenia 0,002. Zapisane w `hyperparams.json`, więc strojenia nie trzeba
powtarzać.

**Uczciwie o strojeniu:** na pełnej walidacji i 3 ziarnach poprawa ensemble wyniosła średnio ok.
8 MW (439,4 → 431,6), ale rozrzut między ziarnami wzrósł z ±1 do ±9 MW, a część zysku XGBoost to
szczęście ziarna 42, na którym stroiliśmy. Na ziarnach niewidzianych przy strojeniu poprawa ok.
6 MW. Kryterium ustalone z góry (poprawa większa niż 2–3 MW) zostało spełnione, więc ustawienia
przyjęliśmy, a rozrzut usunęło potem uśrednianie po 5 ziarnach.

## Pojęcia z tego rozdziału

- **Trening:** uczenie modelu na przykładach z przeszłości.
- **Drzewo decyzyjne, las losowy, XGBoost:** modele z drzew; bagging = drzewa niezależne,
  boosting = drzewa poprawiające się po kolei.
- **MLP:** prosta sieć neuronowa z warstwami ukrytymi.
- **Embedding:** wyuczony wektor liczb opisujący kategorię (np. godzinę).
- **Early stopping:** zatrzymanie treningu, gdy wynik na danych sprawdzających przestaje się
  poprawiać.
- **Ensemble:** średnia z kilku modeli.
- **Ziarno losowości (seed):** liczba, od której zaczyna się losowanie; to samo ziarno daje ten
  sam wynik.
- **Hiperparametr, strojenie, Optuna, TPE:** ustawienia modelu, ich dobór, biblioteka i algorytm
  do tego.
- **Cel względny:** prognoza jako proporcja do średniej z ostatnich 7 dni.
