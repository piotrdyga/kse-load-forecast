# 8. Nadzór nad modelem

Model działa codziennie, więc trzeba wiedzieć, czy dalej jest dobry, a jeśli nie, to dlaczego.
Ten rozdział opisuje tabele nadzoru w BigQuery (`kse_monitoring`, budowane przez dbt) i regułę
decyzji o nowej wersji modelu. Szczegóły techniczne są w `docs/monitoring.md`.

## 8.1 Dwa pytania

1. **Czy model jest nadal wystarczająco dobry?** Błędy wobec PSE.
2. **Jeśli nie, to dlaczego?** Dryf danych wejściowych, czyli warunki inne niż te, na których
   model się uczył.

Model jest zamrożony (rozdział 5), więc nadzór nie zmienia go sam. Daje liczby do decyzji
człowieka.

## 8.2 Błędy z 28 dni (`mon_forecast_error_rolling`)

Dla każdego dnia z pełnym rzeczywistym zapotrzebowaniem liczymy nasz MAE z 7 i 28 dni, MAE PSE na
**tych samych godzinach**, ich stosunek i bias.

**Dlaczego porównujemy z PSE, a nie ze stałą liczbą:** zima jest trudniejsza dla każdej prognozy.
MAE 550 MW w styczniu mówi niewiele, ale MAE o 25% wyższy niż u PSE na tych samych godzinach mówi
dużo.

| status | reguła (28 dni) |
|---|---|
| `insufficient_data` | mniej niż 14 pełnych dni (np. na początku działania) |
| `alert` | MAE > 1,25 × MAE PSE albo bias powyżej 400 MW (w którąkolwiek stronę) |
| `watch` (do obserwacji) | MAE > 1,10 × MAE PSE albo bias powyżej 300 MW |
| `ok` | w pozostałych przypadkach |

**Progi sprawdzone na holdoucie** (tym samym zapytaniem SQL, zanim pojawiły się dane na żywo):
46 dni `ok`, 26 `watch`, 31 `alert`, 13 za mało danych. `alert` pojawił się od 24 listopada do
połowy grudnia, czyli dokładnie w miesiącu, który był naprawdę zły (listopad: 593 wobec 398 MW),
a we wrześniu i październiku było `ok`. Progi biasu są wyżej niż średni bias z holdoutu (+260 MW),
żeby znane zaniżanie samo nie dawało alarmu.

**Szum:** 28 dni to 672 godziny, ale nawet wtedy jedna fala mrozów potrafi zmienić MAE o
dziesiątki MW. Dlatego jeden dzień `alert` to powód, żeby się przyjrzeć, a nie żeby zmieniać model.

## 8.3 Dryf danych wejściowych (`mon_input_drift_daily`)

**Dryf** oznacza, że dane, które model widzi teraz, różnią się od danych, na których się uczył.
Model jest wiarygodny tylko w warunkach podobnych do treningu.

Mierzymy go **wobec tej samej pory roku w poprzednich latach** (±15 dni), więc zimny styczeń
porównujemy z wcześniejszymi styczniami, a nie z lipcem. Miara to **z-score**: o ile odchyleń
standardowych wartość różni się od zwykłej dla tej pory roku (0 = zupełnie typowo, 2 = bardzo
nietypowo). Uśredniamy go z 14 dni, a dryf to średnia większa niż 1,5 co do wartości.

- **Dryf temperatury:** nietypowo zimny albo ciepły okres. Wyjaśnia błędy (model jest najsłabszy
  przy mrozie).
- **Dryf zapotrzebowania razem z temperaturą:** normalny (zimno = więcej ogrzewania).
- **Dryf zapotrzebowania bez dryfu temperatury:** najciekawszy przypadek. Poziom zapotrzebowania
  zmienił się z powodu, którego model nie zna (gospodarka, więcej paneli na dachach, nowi duzi
  odbiorcy).
- **Pogorszona prognoza pogody:** średni błąd prognozy temperatury z 14 dni większy niż 1 °C
  (zwykle 0,53). Wtedy nasze błędy mogą pochodzić z wejścia, a nie z modelu.
- **Zimniej niż kiedykolwiek w historii:** godzina zimniejsza niż wszystkie wcześniejsze. Model
  musi wtedy ekstrapolować.

**Co pokazuje historia:** dryf temperatury w styczniu i lutym 2026 (ciężka zima, w której model był
najsłabszy) i **dryf zapotrzebowania bez dryfu temperatury w grudniu 2026** (17 dni, z-score ok.
+1,2 przy temperaturze −0,4). To pasuje do zaniżania na holdoucie w listopadzie i grudniu, ale jest
tylko wskazówką, a nie udowodnioną przyczyną.

## 8.4 Stan bieżący (`mon_model_health`)

Jeden wiersz: ostatni status błędów, ostatnie flagi dryfu, data ostatniej prognozy, najniższa
prognozowana temperatura jutra wobec najzimniejszej godziny w historii i lista `reasons`, czyli
co wymaga uwagi, prostymi słowami (pusta = wszystko w porządku). Z tej tabeli korzysta asystent,
gdy ktoś pyta „czy model działa dobrze?”.

Test dbt zamienia trzy sytuacje na **ostrzeżenie** w logu przebiegu (nigdy na błąd, żeby codzienny
przebieg się nie zatrzymał): status `alert`, brak nowej prognozy od 2 dni (przebieg nie działa) i
jutro zimniej niż kiedykolwiek w historii.

## 8.5 Reguła decyzji o wersji 2

- Decyzja **po co najmniej 90 pełnych dniach na żywo** (najwcześniej koniec marca 2027), potem co
  kwartał. Wcześniej tylko przy `alert` przez 14 dni z rzędu.
- Prace nad wersją 2 zaczynamy, jeśli w całym okresie: MAE jest o ponad 5% wyższy niż u PSE, albo
  `alert` był przez co najmniej 30 dni, albo bias jest większy niż 200 MW (najtańsza poprawka:
  korekta biasu, najpierw sprawdzona w walidacji).
- Dryf podpowiada, **co** zmienić: błędy przy mrozie → więcej historii lub cechy dla zimna; dryf
  zapotrzebowania bez temperatury → cecha poziomu lub korekta biasu; zła prognoza pogody → wejście,
  a nie model.
- **Jak sprawdzimy wersję 2:** ta sama walidacja na kilku ziarnach, a potem co najmniej 4 tygodnie
  pracy **równolegle** z wersją 1 (tryb cienia: obie prognozy zapisywane, pokazywana tylko wersja
  1). Wersja 2 zastąpi 1 tylko wtedy, gdy będzie lepsza na tych nowych tygodniach.

**Dlaczego tak ostrożnie:** zmiany modelu po jednym złym tygodniu to dopasowywanie się do szumu.
Reguła ustalona z góry chroni przed decyzjami pod wpływem chwili.

## 8.6 Powiadomienia (SMS i mail) i dashboard

Nadzór sam z siebie tylko liczy tabele, więc od 28.12.2026 dochodzą do tego **powiadomienia** z
Google Cloud Monitoring (reguły w `cloud/alerts/`, zakładane skryptem `cloud/setup_alerts.py`):

- **Prognoza się nie policzyła:** ostatnia z 3 prób codziennego zadania skończyła się błędem.
  Powiadomienie ok. 2 minuty po błędzie.
- **Brak udanej prognozy od 25 godzin:** łapie też sytuację, gdy zadanie w ogóle nie ruszyło
  (np. harmonogram nie zadziałał albo wyłącznik kosztów odpiął rozliczenia). Brak danych liczy się
  tu jak problem, a nie jak „wszystko w porządku”.
- **Model wszedł w stan `alert`:** tylko przy **zmianie** statusu, nie codziennie, bo alert może
  trwać tygodniami, a codzienny SMS o tym samym szybko przestaje być czytany. Poprzedni status jest
  zapisany w pliku w buckecie.
- **Asystent AI nie odpowiada:** od razu przy problemie z logowaniem albo braku środków na koncie
  Claude API, przy innych błędach dopiero, gdy są 3 w ciągu 30 minut; najwyżej jeden SMS na 6 godzin.
  Zwykłe limity pytań nie wywołują alarmu.
- **Środowy przegląd (12:00):** krótki stan zwykłymi słowami, np. „Sredni blad z 28 dni: nasz
  410 MW, PSE 395 MW. Pogoda i dane w normie. Ocena: w normie.”, jako przypomnienie, żeby zajrzeć
  do modelu.

SMS ma dwie części: naszą treść (bez polskich znaków, do 160 znaków, bo polskie litery zmniejszają
pojemność SMS-a o ponad połowę) i dopisek Google z krótką nazwą alarmu, np. „[Google] ALRT-Warning
KSE prognoza nie policzyla sie”. Mail zawiera dodatkowo kilka zdań, co się stało i co zrobić.

Kanały: SMS i mail jako zapas (Google sam pisze, że SMS nie jest w pełni niezawodny). Numer telefonu
jest wpisany i potwierdzony tylko w konsoli Google, nigdy w repozytorium. Dziś alerty są darmowe;
Google zapowiada opłaty najwcześniej od 1.09.2027 (ok. 0,35 USD miesięcznie za regułę z 25 h, reguły
na logach bez opłat za punkty).

**Dashboard** w Looker Studio (darmowy) czyta dwie małe tabele: `mon_dashboard_daily` (jeden wiersz
na dzień: błąd nasz i PSE, bias, okno 28 dni, status, dryf) i `mon_model_health`. Układ:
`docs/dashboard.md`.

**Na rozmowę:** „Alarmy są ustawione tak, żeby budziły tylko wtedy, gdy trzeba coś zrobić: przy
awarii, przy braku przebiegu i przy wejściu modelu w alert, a nie codziennie przy tym samym stanie”.

## Pojęcia z tego rozdziału

- **Dryf danych (data drift):** zmiana danych wejściowych wobec danych treningowych.
- **Z-score:** o ile odchyleń standardowych wartość odbiega od średniej.
- **Reguła alertu (alerting policy):** warunek w Cloud Monitoring, który przy spełnieniu otwiera
  incydent i wysyła powiadomienie na wybrane kanały.
- **Tryb cienia (shadow mode):** nowy model liczy prognozy obok starego, ale ich nie pokazuje,
  dopóki nie udowodni, że jest lepszy.
