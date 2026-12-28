# 4. Sprawdzanie wyników: walidacja i test końcowy

Model, który świetnie pasuje do danych, na których się uczył, wcale nie musi dobrze prognozować
przyszłości. Ten rozdział opisuje, jak sprawdzaliśmy model uczciwie, czyli na danych, których
w chwili nauki „nie widział”, i jak odróżnić prawdziwą poprawę od przypadku.

## 4.1 Miary błędu

- **MAE** (mean absolute error, średni błąd bezwzględny): o ile megawatów średnio myli się
  prognoza w jednej godzinie, bez względu na kierunek. Główna miara projektu. Przykład: prognoza
  20 000 MW, a było 20 400 MW, czyli błąd 400 MW.
- **Bias** (obciążenie, błąd systematyczny): średnia z (rzeczywiste − prognoza). U nas **plus
  znaczy, że model zaniża**, a minus, że zawyża. Model może mieć małe MAE i duży bias, jeśli myli
  się zawsze w tę samą stronę.
- **RMSE** (pierwiastek ze średniego kwadratu błędu): liczona pomocniczo, mocniej karze duże
  pomyłki.

**Dlaczego MAE:** jest w megawatach, łatwo ją wytłumaczyć i porównać z PSE. Modele są uczone tak,
żeby minimalizowały właśnie błąd bezwzględny (rozdział 3).

## 4.2 Podział danych: część deweloperska i holdout

Dane od 14.06.2024 dzielimy na dwie części:

- **część deweloperska** (do 31.08.2026): na niej robimy wszystko: analizę danych, wybór cech,
  wybór modelu, strojenie,
- **holdout** (od 1.09.2026): odłożony na **jedną, końcową ocenę**. Nie wolno go używać ani
  w analizie, ani przy wyborze modelu.

**Dlaczego tak:** każda decyzja podjęta po zobaczeniu wyniku na jakichś danych sprawia, że model
jest trochę „dopasowany” do tych danych. Jeśli tych samych danych używamy i do wyboru, i do
końcowej oceny, wynik jest zbyt optymistyczny. Holdout to egzamin, do którego się nie
podgląda pytań.

## 4.3 Walidacja krzyżowa w czasie (14 miesięcy)

Do porównywania wariantów używamy **walidacji krzyżowej z rosnącym oknem** (expanding window,
inaczej walk-forward):

```
fold 1:  [nauka: 06.2024 – 06.2025]  [test: 07.2025]
fold 2:  [nauka: 06.2024 – 07.2025]  [test: 08.2025]
...
fold 14: [nauka: 06.2024 – 07.2026]  [test: 08.2026]   | holdout od 09.2026
```

Przed każdym miesiącem testowym model uczy się **od nowa** na wszystkim, co było wcześniej, i
prognozuje każdą godzinę tego miesiąca. Wynik walidacji to MAE ze wszystkich 14 miesięcy razem.

**Dlaczego nie zwykła walidacja z losowym podziałem:** w losowym podziale model uczyłby się na
przyszłości (np. na grudniu) i był sprawdzany na przeszłości (np. na listopadzie). W szeregach
czasowych sąsiednie godziny są bardzo podobne, więc wynik byłby mocno zawyżony. W praktyce zawsze
prognozujemy przyszłość z przeszłości, więc walidacja musi wyglądać tak samo.

**Dlaczego miesiące:** miesiąc to dość godzin (ok. 720), żeby wynik był stabilny, i dość foldów
(14), żeby zobaczyć różne pory roku, w tym mroźną zimę 2025/26.

**Prognoza PSE jest liczona na tych samych godzinach**, więc porównanie jest jeden do jednego.

## 4.4 Szum wyniku: kiedy różnica jest prawdziwa

To samo ustawienie modelu z innym **ziarnem losowości** (rozdział 3.4) daje trochę inny wynik.
Zmierzyliśmy, że:

- odchylenie standardowe MAE całej walidacji między ziarnami to ok. 1–3 MW (dla modelu
  z 5 ziarnami ok. ±2 MW),
- dla samej zimy 6–11 MW, czyli zimowe liczby potrafią skakać o 10–20 MW,
- nawet drobna zmiana danych (opad różny o najwyżej 0,03 mm po ponownym pobraniu z Open-Meteo)
  zmieniła MAE o 2,4 MW.

**Reguła:** różnica 2–3 MW to remis. Warianty porównujemy na kilku ziarnach (zwykle 3) i
przyjmujemy zmianę tylko wtedy, gdy jest lepsza wyraźnie i przy większości ziaren. **Kryterium
przyjęcia ustalamy przed eksperymentem**, a nie po zobaczeniu wyniku, żeby nie naginać go do
wyniku. Przy tych samych danych i tym samym ziarnie wyniki są w pełni powtarzalne.

Przykład z historii projektu: zimowy zysk jednej zmiany (mróz 656 → 607 MW) okazał się szumem.
Po ponownym pobraniu danych zniknął.

## 4.5 Wyniki walidacji

Stan po wszystkich ulepszeniach (26 grudnia 2026): **wybrany model 419 MW (±2)**, PSE 433 MW.
Tabela wszystkich kandydatów (2 grudnia 2026, jedno ziarno, przed strojeniem i uśrednianiem
po ziarnach):

| model | MAE [MW] | bias [MW] | miesiące lepsze od PSE |
|---|---|---|---|
| PSE | 433 | −157 | – |
| ensemble (wybrany) | 438 | +57 | 8 z 14 |
| sieć, cel względny | 468 | +73 | 7 z 14 |
| sieć, cel w MW | 477 | +60 | 7 z 14 |
| XGBoost, cel względny | 509 | +37 | 6 z 14 |
| XGBoost, cel w MW | 520 | +113 | 2 z 14 |
| las losowy | 564 | +86 | 3 z 14 |
| prognoza naiwna | 990 | +5 | 0 z 14 |

**Jak zmieniał się wynik:** 458 MW (30 listopada) → bezwładność cieplna → uzupełnienie dziury
w zachmurzeniu → 442 → 16 miast z wagami GUS → 438 → strojenie → ok. 432 → 5 ziaren → **419**.
Uwaga: część zmiany 458 → 442 to nie poprawa modelu, tylko zmiana zbioru oceny (wróciło 164 h
z kwietnia 2026, łatwych dla nas i trudnych dla PSE). Realna poprawa w tym kroku to ok. 11 MW
z bezwładności cieplnej.

## 4.6 Gdzie model jest dobry, a gdzie słaby (walidacja)

- **Poza zimą model pobija PSE** (409 wobec 434 MW). W zwykłe dni jest minimalnie lepszy (418
  wobec 429).
- **Zima to przewaga PSE** (546 wobec 431 MW). Styczeń 2026: 664 wobec 408 MW.
- **Mróz poniżej −5 °C** (551 godzin): model 655 MW, PSE 408. Sieć radzi sobie z mrozem dużo
  lepiej niż drzewa (sieć 673, XGBoost 1014, las 1149 MW), bo drzewa nie umieją wyjść poza
  zakres treningu. Przy mrozie model zaniża średnio o ok. 355 MW.
- **Dni nietypowe** są 1,4–2,1 razy gorsze niż u PSE: dni mostowe 1034 wobec 484 MW, święta 854
  wobec 530, okres 24.12–6.01 765 wobec 546. Kwiecień 2026 (Wielkanoc) 628 wobec 473 MW.
- **Pora dnia:** od 8:00 do 23:00 model jest na poziomie PSE albo lepszy (lepszy w 14 z 16
  godzin). Cała strata jest w nocy i rano (0–7, ok. 20–55 MW).

**Dlaczego zima jest trudna:** w danych są tylko dwie zimy, a tylko jedna była mroźna (2025/26:
551 godzin poniżej −5 °C wobec 79 rok wcześniej). Model uczył się mrozu na bardzo niewielu
przykładach, a PSE ma dużo dłuższą historię i doświadczenie operatora.

## 4.7 Test końcowy na holdoucie (26 grudnia 2026, wykonany raz)

**Protokół ustalony przed wynikiem:** model zamrożony (cechy, ustawienia, 15 modeli, ziarna
42–46), nauczony **raz** na wszystkich danych do 31.08.2026, prognoza każdej godziny od 1.09 do
25.12.2026 (2785 godzin, bez braków). Bez ponownego uczenia w trakcie (w walidacji model uczył się
od nowa co miesiąc), więc test jest ostrożny, czyli raczej zaniża możliwości modelu.

| okres | nasz MAE | PSE MAE | nasz bias | PSE bias |
|---|---|---|---|---|
| **całość** | **408** | **403** | +260 | −186 |
| zwykłe dni (2689 h) | 399 | 398 | +266 | −202 |
| dni nietypowe (96 h) | 663 | 518 | +95 | +263 |
| wrzesień 2026 | 301 | 370 | +217 | −197 |
| październik 2026 | 340 | 300 | +194 | −168 |
| listopad 2026 | 593 | 398 | +484 | +34 |
| grudzień 2026 (do 25.12) | 401 | 574 | +126 | −461 |

**Wnioski:**

- Na nowych danych model jest **na poziomie PSE** (408 wobec 403 MW, w zwykłe dni remis 399
  wobec 398). Lepszy we wrześniu i grudniu, wyraźnie gorszy w listopadzie.
- Wynik walidacji (419) się potwierdził. Holdout obejmuje inne miesiące, więc liczby nie są wprost
  porównywalne.
- **Główny problem: model systematycznie zaniża** (bias +260 MW, w listopadzie +484), a PSE
  zawyża. Możliwe przyczyny (niesprawdzone): brak ponownego uczenia przez prawie 4 miesiące
  i początek sezonu grzewczego. Dlatego w produkcji model uczy się od nowa codziennie
  (rozdział 5), a decyzję o wersji 2 podejmiemy na podstawie nadzoru (rozdział 8).
- Holdoutu **nie używamy ponownie** do strojenia ani wyboru. Każda zmiana teraz byłaby
  dopasowaniem do egzaminu, który już się odbył.

## Pojęcia z tego rozdziału

- **MAE, bias, RMSE:** średni błąd bezwzględny, błąd systematyczny (u nas plus = zaniżanie),
  pierwiastek ze średniego kwadratu błędu.
- **Holdout:** dane odłożone na jedną końcową ocenę.
- **Walidacja krzyżowa z rosnącym oknem (walk-forward):** wielokrotne uczenie na przeszłości
  i testowanie na kolejnym okresie.
- **Fold:** jeden krok walidacji (u nas jeden miesiąc testowy).
- **Szum wyniku:** zmiana wyniku wynikająca z losowości, a nie z lepszego modelu.
- **Ekstrapolacja:** prognoza dla warunków spoza zakresu danych treningowych (np. mróz silniejszy
  niż kiedykolwiek wcześniej).
