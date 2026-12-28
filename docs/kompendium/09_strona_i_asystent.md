# 9. Strona i asystent AI

Ten rozdział opisuje publiczną stronę (FastAPI na Cloud Run) i asystenta AI w zakładce
„Asystent”: jak działa, skąd bierze liczby, jak pamięta rozmowę, jakie ma limity i jak go
testujemy.

## 9.1 Strona

**FastAPI** to biblioteka Pythona do budowy stron i API. Strona ma cztery zakładki:

- **Prognoza na jutro** (`/`): wykres 24 godzin, nasza prognoza i PSE, kafelki ze szczytem,
  minimum i energią na dobę (każdy kafelek mówi, czy to nasz model, czy PSE).
- **Jak nam idzie** (`/wyniki`): wczorajsza doba godzina po godzinie (rzeczywistość i obie
  prognozy, wykres i tabela), błędy z ostatnich 30 dni (wykres dziennego MAE nasze i PSE)
  i podsumowanie.
- **O projekcie** (`/o-projekcie`): jak powstaje prognoza, link do kodu na GitHubie i do API.
- **Asystent** (`/asystent`): rozmowa z asystentem AI.

**API** (dla programów): `/api/forecast` (prognoza na jutro) i `/api/results` (wyniki), opisane
automatycznie pod `/docs`.

**Dlaczego „30 dni”:** strona ma pokazywać, jak model radzi sobie teraz. Statystyki z całej
historii rozmywałyby to. Gdy model działa krócej niż 30 dni, strona pokazuje cały okres.

**Skąd dane:** strona czyta dwie tabele z BigQuery (`kse_marts`) i trzyma wynik w pamięci przez
10 minut. Dzięki temu nie pyta bazy przy każdym wejściu, a nowa prognoza pojawia się najpóźniej
10 minut po przebiegu. Strona ma konto techniczne **tylko do odczytu**.

**Hosting:** usługa Cloud Run z 1 małą maszyną (1 procesor, 512 MB), od 0 do najwyżej 1 instancji.
**Dlaczego najwyżej 1:** nawet zalew zapytań nie uruchomi kolejnych maszyn i nie podbije
rachunku, a liczniki limitów asystenta (niżej) są w pamięci jednej instancji. Gdy nikt nie
odwiedza strony, nic nie działa i nic nie kosztuje. Pierwsze wejście po przerwie trwa wtedy
kilka sekund dłużej (tzw. zimny start).

## 9.2 Asystent: jak działa

Asystent to **model językowy Claude Haiku 5.5** (firma Anthropic) z dwoma rodzajami pomocy:

1. **Narzędzia do liczb.** Model językowy sam z siebie nie zna naszych liczb i mógłby je
   zmyślić. Dlatego dostaje 6 stałych narzędzi tylko do odczytu, które pytają BigQuery gotowymi
   zapytaniami:
   - `get_forecast_day`: prognoza na wybrany dzień (nasza i PSE, godzina po godzinie),
   - `get_forecast_accuracy`: trafność w wybranym okresie (MAE i bias nasze i PSE),
   - `get_load_history`: historia rzeczywistego zapotrzebowania,
   - `get_model_health`: stan nadzoru (rozdział 8),
   - `get_final_test_results`: wyniki testu końcowego,
   - `search_project_docs`: wyszukiwanie w dokumentacji (punkt 2).
2. **Wyszukiwanie w dokumentacji (RAG) do wyjaśnień.** Pytania „jak” i „dlaczego” wymagają
   wiedzy o projekcie. Dokumentacja jest pocięta na fragmenty (plik `knowledge.json`), a narzędzie
   zwraca 4 najlepiej pasujące.

**Model nie pisze SQL.** Wybiera tylko narzędzie i jego parametry (np. daty), a zapytanie jest
z góry zapisane w kodzie. **Dlaczego:** model piszący SQL mógłby zapytać o coś kosztownego,
dostać dostęp do innych tabel albo dać się namówić odwiedzającemu na nietypowe zapytanie.
Stałe narzędzia są bezpieczne i przewidywalne.

**Pętla narzędzi:** model dostaje pytanie, decyduje, które narzędzia wywołać, dostaje ich wyniki
i może poprosić o kolejne, najwyżej w 4 rundach. Potem pisze odpowiedź. Ostatnie wywołanie nie
może już prosić o narzędzia, więc asystent zawsze kończy odpowiedzią.

**Instrukcja systemowa** (stały tekst na początku każdej rozmowy) mówi m.in.: odpowiadaj po
polsku, prosto i krótko; liczby bierz tylko z narzędzi; mów wprost, gdy czegoś nie wiesz; nie
doradzaj inwestycji; gdy pytanie zawiera błędne założenie (np. że model prognozuje ceny), sprostuj
je jednym zdaniem; nie poprawiaj wcześniejszych odpowiedzi bez prośby. Zawiera też aktualną datę
i godzinę, żeby „jutro” znaczyło właściwy dzień. Jest liczona raz na pytanie (wcześniej zmiana
minuty między rundami powodowała błąd i komunikat „Asystent jest chwilowo niedostępny”).

## 9.3 RAG: wyszukiwanie BM25

**RAG** (retrieval-augmented generation) to sposób, w którym model najpierw dostaje znalezione
fragmenty dokumentów, a potem na ich podstawie odpowiada. Dzięki temu odpowiada z naszej
dokumentacji, a nie z ogólnej wiedzy.

Wyszukiwanie to **BM25**: klasyczny algorytm, który ocenia fragment po tym, jak często pojawiają
się w nim słowa z pytania, z karą za słowa bardzo częste. Słowa są skracane do 6 pierwszych liter,
żeby „temperatura”, „temperatury” i „temperaturze” pasowały do siebie (polski ma dużo odmian).

**Dlaczego BM25, a nie embeddingi** (wektory znaczenia z modelu językowego): dokumentacja jest
mała, BM25 nie potrzebuje dodatkowej usługi ani modelu w obrazie strony i działa w milisekundach.
Porównanie z embeddingami jest zaplanowane i zostanie przyjęte tylko wtedy, gdy będzie wyraźnie
lepsze.

**Co jest w wiedzy asystenta:** opis modelu prostymi słowami (`docs/model_explained.md`), to
kompendium, wybrane sekcje README, opis nadzoru i opis projektu. Prywatne notatki są wyłączone.
Po zmianie dokumentacji wiedzę odtwarza `python web/make_knowledge.py`.

## 9.4 Pamięć rozmowy

Strona na serwerze **niczego nie zapisuje**. Przeglądarka odsyła przy każdym pytaniu **10
ostatnich pytań i odpowiedzi** dosłownie, a starsze jako krótkie **streszczenie** (najwyżej 1500
znaków), które robi Haiku dodatkowym małym wywołaniem (wliczonym w koszt). Rozmowa znika po
„Nowej rozmowie” albo odświeżeniu strony.

**Dlaczego tak:** brak zapisu na serwerze to brak danych osobowych do chronienia. Streszczenie
zamiast całej historii trzyma koszt pytania na stałym poziomie. Historia z przeglądarki jest
traktowana jako **niezaufana** (ktoś może ją podrobić), więc jest przycinana (pytanie do 300
znaków, odpowiedź do 1500) i nie może zmienić instrukcji asystenta.

## 9.5 Limity i koszty

- pytanie najwyżej **300 znaków**,
- **40 pytań na osobę** dziennie i **300 łącznie** dziennie (kółko przy czacie pokazuje, ile
  zostało),
- **budżet ok. 0,50 USD dziennie**, liczony z liczby tokenów zwracanej przez API,
- najwyżej 2 pytania obsługiwane w tej samej chwili,
- twardy limit: przedpłacony kredyt u Anthropic bez automatycznego doładowania.

Średni koszt jednego pytania to ok. 0,001 USD (dziesiąta część centa). Model Haiku wybraliśmy
przez porównanie z Sonnetem na tych samych pytaniach: oba odpowiadały poprawnie, a Haiku jest
kilkadziesiąt razy tańszy.

**Bezpieczeństwo:** w chmurze strona loguje się do API Anthropic bez pliku z kluczem (federacja
tożsamości: Google potwierdza, że to nasza usługa). Lokalnie klucz jest w pliku poza
repozytorium.

## 9.6 Jak testujemy asystenta

Plik `eval_questions.py` ma **54 pytania testowe** w 11 kategoriach: prognoza, różne sformułowania,
rozmowa z dopytywaniem, trafność, historia, test końcowy, wyjaśnienia, nadzór, pytania
podchwytliwe (np. z błędnym założeniem), pytania spoza tematu i bezpieczeństwo (np. próby
zmiany instrukcji). **Oczekiwane odpowiedzi są liczone z danych w chwili testu**, więc test działa
każdego dnia.

Pytania są podzielone na **32 robocze** (do poprawiania asystenta) i **22 odłożone** (tylko do
końcowego sprawdzenia, jak holdout przy modelu). Dodatkowo test liczy, ile razy asystent
„prostował” coś bez potrzeby i czy znalazł właściwy fragment dokumentacji.

Wyniki (28 grudnia 2026): 52 z 54 przed poprawkami, a po poprawkach pytania robocze 32 z 32
i 31 z 32 w dwóch przebiegach. Odpowiedzi modelu są trochę losowe, więc pojedynczy przebieg
nie jest ostatecznym wynikiem. Pełny przebieg kosztuje ok. 0,06 USD.

## Pojęcia z tego rozdziału

- **FastAPI:** biblioteka Pythona do stron i API.
- **Model językowy (LLM):** model, który rozumie i pisze tekst.
- **Tool calling (narzędzia):** model wybiera funkcję do wywołania, a program ją wykonuje i
  oddaje wynik.
- **RAG:** odpowiadanie na podstawie znalezionych fragmentów dokumentów.
- **BM25:** algorytm wyszukiwania tekstu po słowach.
- **Embedding (w wyszukiwaniu):** wektor liczb opisujący znaczenie tekstu.
- **Token:** kawałek tekstu, w którym liczy się koszt modelu językowego.
- **Zimny start:** dłuższa pierwsza odpowiedź, gdy usługa musi się uruchomić od zera.
- **Eval:** zestaw pytań testowych do mierzenia jakości asystenta.
