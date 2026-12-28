# 10. Ograniczenia, koszty i słowniczek

## 10.1 Słabe strony modelu (uczciwie)

- **Zima i mróz.** W walidacji zimą 546 MW wobec 431 u PSE, przy mrozie poniżej −5 °C 655 wobec
  408. Przyczyna: tylko dwie zimy w danych, z czego jedna mroźna.
- **Systematyczne zaniżanie.** Na teście końcowym bias +260 MW (w listopadzie +484). Przyczyna
  niepotwierdzona; codzienne uczenie od nowa i nadzór mają to wyjaśnić.
- **Dni nietypowe** (mostowe, święta, okres świąteczny): 1,4–2,1 razy gorzej niż PSE. Jest ich
  w danych za mało, żeby model nauczył się ich dobrze. Do tego lag tygodniowy po święcie podpowiada
  za niski poziom.
- **Noc i ranek** (0–7): tu model traci do PSE 20–55 MW, a od 8:00 do 23:00 jest na poziomie PSE
  albo lepszy.
- **Wyniki mają szum** 2–3 MW (zimą więcej). Małe różnice między wariantami nic nie znaczą.

## 10.2 Czego projekt nie robi

- Nie prognozuje pogody ani cen energii (pogodę bierze z gotowej prognozy).
- Nie prognozuje kwadransów ani dalej niż na jutro.
- Nie używa prognozy PSE jako cechy (to byłoby ściąganie).
- Nie testował dużych sieci (LSTM, transformery, N-BEATS) ani prognoz z przedziałem niepewności.
- Nie poprawia modelu na podstawie testu końcowego; zmiany tylko według reguły z rozdziału 8.

## 10.3 Pomysły na dalsze prace (nierozpoczęte)

1. Dni nietypowe: np. cecha „dzień przed świętem”, Wielkanoc i święta ruchome. Kryterium
   przyjęcia ustalić przed eksperymentem.
2. Sprawdzenie, czy wiatr i opad są potrzebne (ablacja; przy remisie prostszy wariant).
3. Lagi w tygodniu po zmianie czasu porównują godziny przesunięte o 1 h (drobny efekt).
4. Korekta biasu, jeśli nadzór pokaże trwałe zaniżanie.
5. Asystent: porównanie wyszukiwania BM25 z embeddingami i ocena odpowiedzi przez drugi model
   językowy (LLM jako sędzia).

## 10.4 Koszty (rząd wielkości)

| element | koszt |
|---|---|
| dane PSE i Open-Meteo | 0 zł (publiczne, bez klucza; Open-Meteo na licencji CC BY 4.0) |
| codzienny przebieg (Cloud Run, Scheduler, bucket, BigQuery) | ok. 1 zł miesięcznie, głównie przechowywanie obrazu |
| strona (Cloud Run) | 0 zł przy małym ruchu (darmowy limit) |
| asystent AI | ok. 0,001 USD za pytanie, najwyżej ok. 0,50 USD dziennie |

Zabezpieczenia: budżet 50 zł miesięcznie na całe konto chmurowe z automatycznym odpięciem
rozliczeń i przedpłacony kredyt u Anthropic bez doładowania.

## 10.5 Słowniczek (wszystkie pojęcia)

- **Ablacja:** sprawdzenie modelu bez jednej grupy cech.
- **API:** sposób pobierania danych przez program z innego serwisu.
- **Bias:** błąd systematyczny; u nas rzeczywiste − prognoza, plus = model zaniża.
- **BigQuery:** hurtownia danych Google.
- **BM25:** algorytm wyszukiwania tekstu po słowach.
- **Bucket:** pojemnik na pliki w Cloud Storage.
- **CI:** automatyczne testy przy każdej zmianie kodu (u nas GitHub Actions).
- **Cecha (feature):** jedna informacja wejściowa modelu.
- **Cel względny:** prognoza jako proporcja do średniej z ostatnich 7 dni.
- **Cloud Run, Cloud Scheduler:** uruchamianie kontenerów na żądanie; budzik w chmurze.
- **DAG:** graf zadań w Airflow.
- **Data leakage (wyciek danych):** użycie informacji, której w chwili prognozy by nie było.
- **dbt:** narzędzie do transformacji danych w SQL z testami.
- **Dryf danych:** zmiana danych wejściowych wobec danych treningowych.
- **Dzień mostowy:** dzień roboczy między dwoma dniami wolnymi.
- **Early stopping:** zatrzymanie treningu, gdy wynik na danych sprawdzających przestaje się
  poprawiać.
- **ECMWF:** Europejskie Centrum Prognoz Średnioterminowych, autor modelu pogodowego.
- **Embedding:** wyuczony wektor liczb opisujący kategorię albo znaczenie tekstu.
- **Ensemble:** średnia z kilku modeli.
- **Eval:** zestaw pytań testowych do mierzenia jakości asystenta.
- **Ekstrapolacja:** prognoza dla warunków spoza zakresu danych treningowych.
- **FastAPI:** biblioteka Pythona do stron i API.
- **Fold:** jeden krok walidacji krzyżowej (u nas miesiąc).
- **Hiperparametr:** ustawienie modelu dobierane przed treningiem.
- **Holdout:** dane odłożone na jedną końcową ocenę.
- **Idempotentność:** powtórzenie kroku daje ten sam wynik.
- **Kontener, obraz (Docker):** spakowany program z bibliotekami; uruchomiona kopia i jej szablon.
- **Kontrakt danych:** warunki, które dane muszą spełniać, zanim pójdą dalej.
- **KSE, PSE:** Krajowy System Elektroenergetyczny; Polskie Sieci Elektroenergetyczne.
- **Lag:** wartość celu sprzed określonego czasu.
- **LLM:** duży model językowy.
- **MAE:** średni błąd bezwzględny.
- **MLflow:** dziennik eksperymentów uczenia maszynowego.
- **MLP:** prosta sieć neuronowa z warstwami ukrytymi.
- **MW, MWh, GWh:** moc; energia (moc × czas); tysiąc MWh.
- **Optuna, TPE:** biblioteka i algorytm do strojenia hiperparametrów.
- **Permutation importance:** ważność cechy mierzona wzrostem błędu po jej przemieszaniu.
- **Prognoza naiwna:** „tyle, co tydzień temu”.
- **RAG:** odpowiadanie na podstawie znalezionych fragmentów dokumentów.
- **RMSE:** pierwiastek ze średniego kwadratu błędu.
- **Seed (ziarno losowości):** liczba startowa losowania; to samo ziarno = ten sam wynik.
- **Stopnie grzania / chłodzenia:** o ile temperatura jest poniżej 15 °C / powyżej 21 °C.
- **Szum wyniku:** zmiana wyniku z powodu losowości.
- **Token:** kawałek tekstu, w którym liczy się koszt modelu językowego.
- **Tool calling:** model wybiera narzędzie, program je wykonuje.
- **Training-serving skew:** różne liczenie cech w treningu i w działaniu.
- **Tryb cienia:** nowy model liczy prognozy obok starego, bez pokazywania ich.
- **UTC:** czas uniwersalny, bez zmiany na letni i zimowy.
- **Walidacja krzyżowa w czasie (walk-forward):** uczenie na przeszłości, test na kolejnym
  okresie, wielokrotnie.
- **XGBoost:** model z drzew budowanych po kolei, każde poprawia błędy poprzednich.
- **Z-score:** o ile odchyleń standardowych wartość odbiega od średniej.
