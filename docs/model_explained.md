# Model prostymi słowami

Ten plik czyta asystent AI na stronie projektu (wyszukuje w nim fragmenty, gdy ktoś pyta „jak” albo
„dlaczego”). Jest pisany dla osoby bez wiedzy technicznej. Liczby pochodzą z README i notatek
metodologicznych projektu.

## Co prognozujemy

Model prognozuje, ile mocy będzie potrzebował Krajowy System Elektroenergetyczny (KSE) w każdej
godzinie jutrzejszej doby, czyli 24 wartości w megawatach (MW). Prognoza powstaje codziennie około
10:00 czasu polskiego i jest porównywana z oficjalną prognozą PSE, operatora sieci przesyłowej.
PSE publikuje swoją prognozę na następny dzień około 9:00 dnia poprzedniego, a rzeczywiste
zapotrzebowanie za każdą godzinę po jej zakończeniu (doba jest rozliczona następnego dnia).
Model nie prognozuje pogody ani temperatury: korzysta z gotowej prognozy pogody jako jednej
z informacji wejściowych.

## Jakie informacje dostaje model (19 cech)

Dla każdej godziny model dostaje 19 informacji (w uczeniu maszynowym nazywa się je cechami):

- Kalendarz (5): godzina doby, dzień tygodnia, miesiąc, czy to weekend, czy to święto.
- Dni nietypowe (2): czy to dzień mostowy (dzień roboczy między świętem a weekendem) i czy to
  okres świąteczny od 24 grudnia do 6 stycznia.
- Pogoda z prognozy (8): temperatura, temperatura odczuwalna, nasłonecznienie, zachmurzenie,
  prędkość wiatru, opad oraz dwie wartości pomocnicze: o ile stopni jest zimniej niż 15 °C
  (ogrzewanie) i o ile cieplej niż 21 °C (klimatyzacja). Pogoda to średnia z 16 miast wojewódzkich,
  ważona zużyciem prądu w województwach. Jest to prognoza sprzed około 2 dni, a nie pomiar,
  bo w chwili liczenia prognozy na jutro prawdziwej pogody jeszcze nie znamy.
- Zapotrzebowanie z przeszłości (3): zapotrzebowanie w tej samej godzinie 2 dni wcześniej,
  tydzień wcześniej oraz średnie zapotrzebowanie z ostatnich 7 dni.
- Bezwładność cieplna (1): jak zimno było średnio przez ostatnie 3 dni. Budynki wychładzają się
  powoli, więc po kilku dniach mrozu potrzeba więcej prądu niż w pierwszym mroźnym dniu.

## Co najbardziej wpływa na prognozę

Sprawdziliśmy to tak: po kolei psujemy modelowi jedną grupę informacji (mieszamy ją losowo)
i patrzymy, o ile rośnie średni błąd prognozy. Im większy wzrost, tym ważniejsza informacja.
Wzrost średniego błędu:

- kalendarz: około 1430 MW (najważniejszy, bo w nocy, w weekendy i w święta zużycie jest dużo niższe),
- zapotrzebowanie sprzed tygodnia: około 670 MW,
- zapotrzebowanie sprzed 2 dni: około 310 MW,
- święta: około 255 MW,
- temperatura: około 150 MW,
- nasłonecznienie i zachmurzenie: około 150 MW,
- średnie zapotrzebowanie z 7 dni: około 90 MW,
- wiatr i opad: około 25 MW,
- bezwładność cieplna: około 23 MW w całym roku, w styczniu około 65 MW.

Temperatura ma mniejszy wpływ, niż mogłoby się wydawać, bo zapotrzebowanie sprzed 2 dni i tygodnia
już częściowo „zawiera” pogodę z tamtych dni. Gdy robi się zimniej niż 15 °C, zapotrzebowanie
rośnie o około 230 MW na każdy stopień.

## Jaki to model

To średnia z trzech modeli: dwóch sieci neuronowych i jednego modelu XGBoost (wiele drzew decyzyjnych).
Każdy z nich uczony jest 5 razy z innym punktem startowym, a wyniki są uśredniane, co daje
stabilniejszą prognozę. Jedna sieć i XGBoost prognozują zapotrzebowanie względem średniej
z ostatniego tygodnia, a nie wprost w MW, co pomaga zimą. Model jest uczony od nowa codziennie
na wszystkich dostępnych danych (od czerwca 2024), ale przepis na model jest zamrożony.

## Jak sprawdzaliśmy model

- Walidacja w czasie: dla każdego z 14 miesięcy (od lipca 2025 do sierpnia 2026) model uczył się
  tylko na wcześniejszych danych i prognozował ten miesiąc. Średni błąd: około 419 MW, PSE 433 MW.
- Test końcowy: raz, na danych, których model nigdy nie widział (1 września – 25 grudnia 2026).
  Średni błąd modelu 408 MW, PSE 403 MW, czyli model jest na poziomie PSE. Najlepiej wypadł we
  wrześniu (301 wobec 370 MW u PSE) i w grudniu (401 wobec 574 MW), najgorzej w listopadzie
  (593 wobec 398 MW).
- Od 27 grudnia 2026 prognozy liczone są codziennie na żywo i porównywane z rzeczywistością
  na stronie „Jak nam idzie”.

## Mocne i słabe strony

- Poza zimą model był w walidacji lepszy od PSE, w zwykłe dni jest na podobnym poziomie.
- Słabiej radzi sobie w silne mrozy, bo w danych jest mało tak zimnych dni i musi wychodzić poza to,
  co widział. Wtedy zwykle zaniża prognozę.
- Słabiej radzi sobie w święta i dni mostowe, bo takich dni jest w danych niewiele.
- Na teście końcowym średnio zaniżał prognozę o 260 MW, a PSE średnio ją zawyżało o 186 MW.

## Pojęcia

- MW (megawat): moc, którą system musi dostarczyć w danej godzinie. W Polsce od około 11 500 MW
  w letnie noce do około 27 600 MW w mroźne dni robocze (luty 2026).
- GWh: energia zużyta w ciągu całej doby (suma godzin).
- Średni błąd (MAE): o ile megawatów średnio myli się prognoza, bez względu na kierunek.
  Mniej znaczy lepiej.
- Bias (błąd systematyczny): rzeczywiste minus prognoza, uśrednione. Plus znaczy, że prognoza była
  za niska, minus, że za wysoka.
- PSE: Polskie Sieci Elektroenergetyczne, operator systemu przesyłowego, który publikuje własną
  oficjalną prognozę zapotrzebowania.
