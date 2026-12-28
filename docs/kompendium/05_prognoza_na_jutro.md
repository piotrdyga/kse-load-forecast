# 5. Prognoza na jutro: co dzieje się przy jednym uruchomieniu

Ten rozdział opisuje polecenie `python -m kse_forecast forecast` (plik `forecast.py`), czyli to,
co codziennie liczy prognozę na następną dobę.

## 5.1 Kroki

1. **Dociągnięcie danych do wczoraj.** Dane PSE (z ponownym pobraniem 3 ostatnich dni i kontrolą
   jakości, rozdział 1.3) i archiwalne prognozy pogody dla 16 miast (ponownie ostatnie 7 dni,
   bo archiwum Open-Meteo uzupełnia je z opóźnieniem). W chmurze ten krok to osobne polecenie
   `update-data`, a prognoza dostaje `--no-update`.
2. **Tabela cech** z całej historii, tymi samymi funkcjami co w walidacji (rozdział 2).
3. **Nauka modelu od nowa** na wszystkich danych: 15 modeli (2 rodzaje sieci i XGBoost, każdy na
   5 ziarnach). Trwa ok. 1,5–2 minuty na zwykłym procesorze.
4. **Pogoda na dziś i jutro** z najnowszej prognozy Open-Meteo (Forecast API), z tego samego
   modelu pogodowego ECMWF i z tym samym modelem zapasowym.
5. **Cechy dla 24 godzin jutra** (`build_forecast_features`): kalendarz jutra, lagi (48 h wstecz
   to wczoraj, czyli już znane), pogoda jutra, bezwładność cieplna z ostatnich 72 h.
6. **Prognoza** = średnia z 15 modeli, zaokrąglona do pełnych MW.
7. **Prognoza PSE**, jeśli jest już opublikowana (PSE publikuje ją około 9:00 dnia poprzedniego),
   zapisywana obok do porównania. Przy wcześniejszym uruchomieniu kolumna jest pusta.
8. **Zapis** do pliku `data/forecasts/forecast_YYYY-MM-DD.csv` (jeden plik na dobę; ponowne
   uruchomienie nadpisuje plik).

Doba w czasie polskim ma 24 godziny, a w dni zmiany czasu 23 albo 25, i prognoza ma wtedy tyle
samo wartości.

## 5.2 Dlaczego model uczy się od nowa codziennie

Przepis (cechy, ustawienia, 15 modeli, ziarna) jest **zamrożony** od testu końcowego. Zmieniają
się tylko dane, na których model się uczy.

**Powód:** na holdoucie model nauczony raz, na danych do 31.08, coraz bardziej zaniżał (bias
+260 MW, w listopadzie +484). W walidacji, gdzie uczył się co miesiąc od nowa, bias był dużo
mniejszy (+50). **Hipoteza (niesprawdzona):** część zaniżania to „starzenie się” modelu, który
nie zna najnowszego poziomu zapotrzebowania. Nie wiemy, czy codzienne uczenie to naprawi, ale
kosztuje tylko ok. 2 minuty obliczeń, a prognoza zawsze korzysta z najświeższych danych.

**Odrzucone alternatywy:** jeden model nauczony raz i używany miesiącami (gorzej na holdoucie);
douczanie tylko nowymi danymi (bardziej złożone, a przy tak małym modelu nauka od zera jest
szybka).

## 5.3 Dlaczego najnowsza prognoza pogody, a nie archiwalna

W treningu pogoda pochodzi z archiwum prognoz z wyprzedzeniem 48 h (rozdział 1.5). Dla przyszłych
godzin ta wartość nie ma jasnego znaczenia (sprawdziliśmy: API zwraca ją nawet dla dni, dla
których taka prognoza jeszcze nie mogła powstać). Dlatego dla dziś i jutra bierzemy najnowszą
prognozę tego samego modelu pogodowego. Jej wyprzedzenie to ok. 16–40 h, więc jest trochę
dokładniejsza niż w treningu. To bezpieczny kierunek: model dostaje pogodę nie gorszą niż ta, na
której się uczył.

## 5.4 Dlaczego rano (10:00)

- Tuż po północy ostatni kwadrans wczorajszej doby w PSE bywa jeszcze pusty i kontrola jakości
  zatrzymałaby pobieranie.
- O 10:00 jest już opublikowana prognoza PSE na jutro, więc możemy ją od razu zapisać obok naszej.
- Najnowsza prognoza pogody z porannego przebiegu modelu ECMWF jest już dostępna.

## 5.5 Wynik i jego zapis

Plik CSV ma kolumny: godzina (UTC i czas polski), nasza prognoza [MW], prognoza PSE [MW],
prognozowana temperatura dla Polski, nazwa modelu, koniec danych treningowych i czas
uruchomienia. Każde uruchomienie dopisuje się też do BigQuery (tabela `forecasts`),
a dbt wybiera dla każdej godziny **ostatnie** uruchomienie (rozdział 7). Przy lokalnym
uruchomieniu w Dockerze z serwerem MLflow przebieg jest dodatkowo zapisywany w dzienniku
eksperymentów, ale tylko po zapisaniu prognozy: awaria MLflow nigdy jej nie blokuje.

Przykład: prognoza na 29 grudnia 2026 (poniedziałek po świętach) przewiduje szczyt 20 882 MW
o 16:00, a PSE 21 675 MW o 13:00.

## Pojęcia z tego rozdziału

- **Zamrożony model (przepis):** cechy i ustawienia, których już nie zmieniamy; zmieniają się
  tylko dane.
- **Starzenie się modelu (model decay):** pogarszanie się modelu w miarę, jak świat oddala się
  od danych, na których się uczył.
- **Forecast API:** serwis z najnowszą prognozą pogody.
