# LMU LoadTelemetry

[English](README.md) · **Polski**

Telemetria offline do **Le Mans Ultimate**. Nagrywa **wszystkie auta na torze** i porównuje Twoje okrążenia
z rywalami: gdzie hamują, kiedy wracają na gaz, którą linią jadą i gdzie tracisz czas. Do tego opony i stint,
równość zakrętów, technika jazdy, setupy, paliwo, plan treningu i inżynier głosowy do VR. Interfejs jest
**po polsku i po angielsku**, w **ciemnym albo jasnym motywie**.

[![LMU LoadTelemetry: wykresy i mapa toru](docs/screenshots/pl/charts-map.png)](docs/screenshots/pl/charts-map.png)

*Wykresy i mapa: delta czasu, prędkość, pedały, bieg i linia po dystansie. Mapa jest zielona tam, gdzie zyskujesz, i czerwona tam, gdzie tracisz.*

| | |
|---|---|
| [![Zbliżenie zakrętu](docs/screenshots/pl/line-comparison.png)](docs/screenshots/pl/line-comparison.png)<br>**Zbliżenie zakrętu**: Twoja linia w kolorach hamulec / bez pedałów / pełny gaz obok linii rywala, z opisem na mapie, np. o ile metrów za wcześnie hamujesz | [![Plan treningu](docs/screenshots/pl/training-plan.png)](docs/screenshots/pl/training-plan.png)<br>**Plan treningu**: zakręty, które kosztują Cię najwięcej, dlaczego i co spróbować |
| [![Technika jazdy](docs/screenshots/pl/driving-technique.png)](docs/screenshots/pl/driving-technique.png)<br>**Technika jazdy**: odpuszczanie gazu na wyjściu, puszczanie hamulca i powtarzalność punktu hamowania w każdym zakręcie | [![Stint i opony](docs/screenshots/pl/stint-tyres.png)](docs/screenshots/pl/stint-tyres.png)<br>**Stint i opony**: spadek tempa, zużycie bieżnika, temperatury opon i ile okrążeń zostało do zmiany |

> Zrzuty pokazują **syntetyczne sesje demo** z `docs/make_showcase.py`. Kierowcy, auta i tory są zmyślone.
> Więcej zrzutów jest w [README po angielsku](README.md). Aplikacja startuje po angielsku: kliknij **Polski**
> w nagłówku. Raport HTML i brief AI są po angielsku.

## Aplikacja Windows (sama się aktualizuje)

Pobierz **`LMU-LoadTelemetry-Setup-….exe`** z
[najnowszego wydania](https://github.com/marekwolny/LMU-LoadTelemetry/releases/latest) i uruchom. Nie wymaga
Pythona ani uprawnień administratora. Instalator nie jest podpisany, więc Windows SmartScreen może
ostrzec: **Więcej informacji → Uruchom mimo to**.

- **Aktualizacje**: aplikacja sprawdza nowe wydanie po starcie i co 6 godzin, pobiera je w tle (nigdy
  w trakcie nagrywania), porównuje SHA-256 i instaluje po zamknięciu okna. **Uruchom ponownie
  i zaktualizuj** robi to od razu. Kliknij numer wersji w prawym dolnym rogu, żeby sprawdzić ręcznie albo
  wyłączyć automat.
- **Twoje dane** (nagrania, analizy, ustawienia) leżą poza folderem programu, domyślnie w
  `%LOCALAPPDATA%\LMU LoadTelemetry`. Aktualizacja i odinstalowanie ich nie ruszają. Jeśli używasz już
  aplikacji ze źródeł, przy pierwszym starcie wskaż jej folder (albo później: numer wersji → **Zmień
  folder danych**), a wszystkie nagrania będą na miejscu.
- **Wydanie nowej wersji**: podnieś `VERSION` w `lmu_version.py` i scal do `main`.
  `.github/workflows/windows-app.yml` zbuduje instalator, wypróbuje go na Windows (instalacja,
  aktualizacja, odinstalowanie) i opublikuje wydanie.

## 0. Uruchamianie ze źródeł

Kliknij dwuklikiem **`START_LMU_TELEMETRY.cmd`** (albo `pythonw lmu_app.py`).
Aplikacja jest w całości lokalna — nie wymaga internetu.

Wszystko jest w **jednym oknie** — wyniki przeglądasz w aplikacji, bez przeglądarki:

- **Pasek nagrywania (góra)** — `● Nagrywaj` / `■ Stop` (albo **F9**), licznik czasu,
  stan na żywo (tor, sesja, liczba aut, najlepszy czas, rozmiar). Z opcją
  „po stopie analizuj i pokaż” nagranie jest od razu analizowane i otwiera się po prawej.
  **Test połączenia** = 10-sekundowa diagnostyka LMU (wynik w logu).
- **Biblioteka (lewa strona)** — tory i ich sesje (najlepszy czas, Twój czas i pozycja).
  Niebieskie = jeszcze bez analizy (dwuklik / Enter analizuje). **Wiersz toru** = analiza
  ze wszystkich sesji z tego toru. Szukanie po torze lub kierowcy, filtr typu sesji,
  „Analizuj nowe” przetwarza wszystko naraz. Prawy przycisk = menu.
- **Motyw i język (nagłówek)** — **Dark theme / Light theme** (Ciemny / Jasny motyw) oraz **Polski / English**.
  Okno otwiera się od nowa w tym samym miejscu, a wybór jest zapamiętany. Raport HTML i brief AI zostają
  po angielsku.
- **Podgląd (prawa strona)**:
  Ekrany są w pięciu grupach: **Wyniki** (Ranking, Klasy i auta), **Jazda** (Wykresy i mapa, Hamowania,
  Plan treningu, Brief AI), **Auto** (Setup, Prowadzenie, Paliwo), **Okrążenia** (Stint i opony, Równość
  zakrętów, Technika jazdy) i **Wyścig** (Plan wyścigu, Postoje, Oszczędzanie paliwa). Każda grupa otwiera ostatnio używany ekran:
  - **Ranking** — kolejność, strata, średnie Δ hamowania / gazu; kolorowy kwadracik wybiera kierowców do wykresów,
  - **Wykresy i mapa** — **delta czasu** (Porównaj X vs Y: gdzie zyskujesz/tracisz),
    stały pasek u góry z czasem obu kierowców w punkcie kursora (klik na wykresie = przypnij
    kursor, klik w pinezkę = odepnij) i szczegółami odcinka: czas, prędkość wejścia / min. /
    wyjścia, o ile metrów wcześniej/później hamujesz i wciskasz pełny gaz,
  - **Odcinki** — pasek nad wykresami + kafelki `H1 +0.08` (kolor = wielkość straty/zysku,
    klik = zoom, najechanie = pokaż miejsce); podział: od hamowania, zakręty (od połowy prostej
    do połowy prostej), co 200 / 100 / 50 m; sortowanie po stracie/zysku; ◀ ▶ lub strzałki =
    następny odcinek; przeciągnięcie dowolnego zakresu pokazuje jego deltę (własny odcinek),
    prędkość / gaz / hamulec / bieg po dystansie + mapa toru (zielony = zysk,
    czerwony = strata); **⛶ Pełny ekran** (F11, Esc wraca) pokazuje same wykresy i mapę; przeciągnij lub
    kółko = zoom, prawy przycisk = przesuń, dwuklik = cały tor, kursor pokazuje wartości
    i pozycję aut na mapie; klik na mapie przybliża to miejsce,
  - **Klasy i auta** — najlepsze czasy Twoje i rywali osobno dla każdej klasy (Hypercar / LMP2 /
    GT3…), opcjonalnie pogrupowane po aucie/zespole; na wierszu toru zbiorczo ze wszystkich
    sesji. Strata do lidera klasy (s i %), sektory najlepszego okrążenia, idealne okrążenie
    (suma najlepszych sektorów), liczba okrążeń. Dwuklik = porównaj na wykresach.
    Δ S1/S2/S3 = w którym sektorze ile tracisz (do lidera klasy, do najlepszych sektorów
    klasy albo „mnie (Ty)”: + = tyle tracisz do danego kierowcy; ▲ = największa strata).
    Widok sektorów: czas + strata w jednej komórce / tylko strata / tylko czasy. Sektory i model auta biorę też z plików wyników LMU
    (`UserData/Log/Results/*.xml`, dopasowanie po czasie startu sesji) — działa też dla
    starszych nagrań.
    „Analiza porównuje: moja klasa” (domyślnie) sprawia, że analiza sesji i toru bierze
    rywali tylko z Twojej klasy — GT3 nie jest porównywane z Hypercarami,
  - **Setup** — rejestrator kopiuje setup, którym jedziesz (`UserData/player/TempModFile.svm`),
    do nagrania (`*.setupN.svm`) na starcie i przy każdej zmianie w trakcie sesji; ★ = setup
    z Twojego najlepszego okrążenia. Nazwa rozpoznawana przez porównanie z `Settings/<tor>`
    („nazwa + N zmian”, gdy zmodyfikowany). Porównanie z setupem z innej sesji albo zapisanym
    plikiem (różnice podświetlone, „tylko różnice”). Do starych nagrań: „Przypisz setup z
    pliku…”. Na wierszu toru: Twoje sesje + setup z najlepszego okrążenia,
  - **Inżynier setupu** (zakładka „Setup engineer”) — sesje z danymi podwozia na torze, pogrupowane
    po setupie z najlepszego okrążenia. Dla wybranego setupu: balans (poślizg przód − tył) w siatce
    zakręty wolne / średnie / szybkie × wejście / środek / wyjście, styl jazdy (trail braking, gaz
    w zakręcie, praca TC), propozycje zmian po 1 kliku (stabilizatory, balans hamulców, dyfer, rake,
    skrzydło, TC) z uzasadnieniem i informacją, czy CDA Safe→Aggressive idzie w tę samą stronę, plus
    uwagi o oponach / prześwicie. Dwuklik włącza/wyłącza zmianę, „Save new setup” zapisuje kopię
    oryginalnego pliku z Settings jako `ENGn <nazwa>.svm`. Tabela historii na dole = porównanie
    przed / po. Online LMU zeruje naciski i grip opon, więc balans liczony jest z kątów poślizgu;
    setup sesji online jest brany z wbudowanej telemetrii gry (Import z gry).
    Sesje z gry (`*_game`) też wchodzą do analizy: plik gry nie ma kątów poślizgu, więc balans
    jest liczony z kierownicy (skręt kół − L·a_boczne/v²), skalibrowany na nagraniach aplikacji tego
    samego auta (`analysis/_steer_calib.json`; LMP2 na Sebring: r = 0,86). Uwaga: w telemetrii LMU
    „G Force Long” to przeciążenie boczne, a „G Force Lat” wzdłużne; dystans na okrążeniu liczony jest
    z prędkości od zdarzenia okrążenia.
  - **Wersje na deszcz** („Rain versions…” w zakładce Setup engineer) — z suchego setupu robi
    `DAMP <nazwa>.svm` (mokro / przesychający tor: skrzydło +1, TC +1, mniejsze ciśnienie hamowania,
    przymknięte kanały hamulców) i `WET <nazwa>.svm` (pełny deszcz: dodatkowo miękkie stabilizatory,
    sprężyny i odbicie, wyższe zawieszenie, więcej preloadu, mniej blokady dyfra). Opony Wet wybierasz
    w garażu; ciśnienie na gorąco na deszczówkach ok. 29,5–30,5 psi (Coach Dave Academy, LMP2).
  - **Prowadzenie** — z pliku `*.chassis.csv.gz` (podwozie Twojego auta, 100 Hz: naciski kół,
    ugięcie zawieszenia, prześwit, kąty poślizgu opon, temperatury, przeciążenia). Na każdym
    zakręcie (wykrywanym z krzywizny toru) osobno wejście / środek / wyjście: balans = poślizg
    opon przód − tył (+ podsterowność, − nadsterowność), nacisk na przód, LLTD przód (podział
    bocznego transferu masy między osie), na zewnętrzne koła, min. prześwit, czas fazy +
    podpowiedź ustawień. Karty: balans średnio, opony (wewn./środek/zewn., ciśnienie, camber),
    prześwit (minimum, przy V max, rake, dobicia). „Porównaj z sesją” = ten sam tor z innym
    setupem: Δ balans i Δ czas na każdym zakręcie. Średnia z 3 najszybszych okrążeń. Tylko
    nowe nagrania (stare nie mają danych podwozia), tylko Twoje auto (rywale ich nie wysyłają),
  - **Paliwo** — zużycie Twojego auta na każde okrążenie z nagrań (wyjazdowe / pomiarowe /
    zjazdowe, stinty, ostrzeżenie „zabrakło paliwa”) + kalkulator: kwalifikacje (wyjazd +
    N pomiarowych + zjazd), wyścig na czas (okrążenia z Twojego tempa + to, na którym kończy
    się czas) albo na okrążenia, okrążenie formujące (zmierzone z 1. okrążenia wyścigu), zapas.
    Domyślnie maksymalne zużycie ze wszystkich sesji tym autem na torze. Gdy sesja ma setup,
    pokazuje też, ile L/okr. zakłada gra i o ile się myli. „Zapisz setup z tym paliwem” tworzy
    kopię wybranego setupu z ustawionym paliwem (LMP2/LMP3: `FuelSetting`, litry = indeks + 5;
    Hypercar/GT3: `VirtualEnergySetting` w %) w `Settings/<tor>` — w grze: Garaż → Setup → Load,
  - Grupa **Wyścig** — na wyścigi z tankowaniem:
    *Plan wyścigu*: liczba postojów, okrążenie i okno każdego z nich, ile dolać, kiedy zmienić opony i kto
    jedzie. Porównuje strategie po łącznym czasie wyścigu (ze zmianą opon i bez, a także o jeden postój mniej
    przy oszczędzaniu paliwa). Tempo, zużycie, strata na alei, tempo tankowania i czas zmiany opon pochodzą
    z Twoich nagrań (szare). Czego jeszcze nie zmierzono, jest założeniem (pomarańczowe), dopóki nie nagrasz
    postoju albo nie wpiszesz własnej liczby. Kierowca może mieć własne tempo i zużycie: `Anna, Jan 1:46.5 5.1`.
    *Postoje*: każdy Twój postój na tym torze tym autem z podziałem na stanie, tankowanie, opony i stratę na
    alei oraz postoje wszystkich aut w sesji.
    *Oszczędzanie paliwa*: w których zakrętach oszczędzasz najwięcej paliwa najmniejszym kosztem czasu,
    z porównania Twoich oszczędnych i paliwożernych okrążeń.
    „czytaj czas postoju i pogodę z gry” (domyślnie wyłączone) pyta działającą na tym komputerze grę
    (`127.0.0.1:6397`) o czas postoju, prognozę deszczu i zapas opon. Tylko odczyt. Ten interfejs jest
    nieoficjalny i może się zmienić po aktualizacji gry,
  - **VR: inżynier głosowy + Panel VR** — podczas nagrywania rejestrator wysyła po każdym
    Twoim okrążeniu zdarzenie `[LAP]`. Przełącznik „inżynier głosowy” czyta: czas okrążenia,
    różnicę do najlepszego, na ile okrążeń starczy paliwa/energii i — w wyścigu — ile zostało postojów,
    kiedy otwiera się okno, kiedy zjechać, ile dolać, ile oszczędzać na okrążenie, żeby ominąć postój,
    i które miejsce w klasie zajmiesz po postoju. Trzy okrążenia przed zjazdem mówi, żeby się szykować i ile
    dolać (przy energii także, ile litrów musi być w baku, bo przy niskim „fuel ratio” bak kończy się pierwszy).
    Gdy paliwa wystarczy do mety, o paliwie i postojach już nie mówi. Głos: Windows (System.Speech); polski, jeśli
    zainstalowany (Ustawienia → Czas i język → Mowa → Dodaj głosy → Polski), inaczej angielski.
    „Panele VR” → „Panel strategii” = czarne okno z dużymi wartościami z tych samych zdarzeń, okno „LMU VR Panel”,
  - **Briefing w wyścigu** (Narzędzia → Briefing w wyścigu, potrzebne trwające nagrywanie) — pozycja i różnice
    w klasie, kto kogo dogania i za ile okrążeń, w których sektorach auto przed Tobą i za Tobą jest szybsze oraz
    ostrzeżenia o pierwszej piątce innych klas („zbliżasz się do P4 GT3”). Sam z siebie od 3. okrążenia, co 1, 2, 3
    albo 5 okrążeń, albo **jednym przyciskiem na kierownicy**: kolejne naciśnięcie w ciągu 10 sekund to następna opcja
    (wszystko, różnice, sektory, inne klasy, paliwo i postoje). Działają tylko przyciski kontrolera od 1 do 32,
  - **Panele VR: telemetria na żywo w goglach** (`vr_panel.py`, bez nagrywania i bez drugiej aplikacji).
    Cztery okna dla OpenKneeboard: *LMU VR Dash* (diody zmiany biegu, bieg, prędkość, obroty, pedały, balans
    hamulców, TC/ABS i wykres 10 s z gonionym okrążeniem jako przerywane linie; żółte na linii
    hamulca = koło się blokuje albo działa ABS, żółty pasek u góry = zablokowane koło), *LMU VR Delta* (do wybranego
    okrążenia, sesji, stintu i poprzedniego), *LMU VR Tyres*, *LMU VR Car* (dolny rząd: uszkodzenia
    przodu, tyłu i zawieszenia w %, dla każdej osi gorsze koło; karoserię gra podaje tylko co ok. 17%, a urwane
    tylne skrzydło to 100%). Przycisk
    „Pokaż panele w OpenKneeboard” dodaje je do gogli i wyłącza tam okna TinyPedala („Cofnij” przywraca
    poprzednie ustawienia); okien nie minimalizuj. „Pokaż na przykładowych danych” pomaga je ustawić.
    **Diody** zapalają się po kolei, a zaraz po ostatniej czerwonej wszystkie robią się niebieskie: wtedy zmień
    bieg (na najwyższym biegu się nie świecą). Drugi wygląd: „diody schodzące do środka”, w którym niebieskie
    robią się trzy środkowe. Używają najlepszych obrotów zmiany biegu Twojego auta: osobno dla każdego
    biegu, takich, przy jakich zmieniają najszybsi w powtórkach z gry (30 aut); `~` oznacza oszacowanie (brak danych
    o aucie: tuż przed odcięciem). „Policz z powtórek gry” liczy to samo z Twoich powtórek; auto, które ma w nich
    więcej szybkich kierowców, dostaje nowe obroty.
    **Najszybsze okrążenia**: historia dla toru i klasy oraz okrążenie do delty. Wczytasz swoje okrążenie,
    okrążenie dowolnego kierowcy z nagrania, plik `.tplap` albo okrążenia z TinyPedal; Twoje szybsze samo
    zastąpi wczytane,
  - **Porównanie linii w zakręcie** — po przybliżeniu mapa w ciemnym stylu: Twoja linia
    kolorowana hamulec / toczenie / pełny gaz, rywal biała przerywana, znaczniki ▲ hamowanie,
    ● szczyt (min. prędkość), ● pełny gaz z opisem różnic, auta przy kursorze,
  - **Plan treningu** — 3 (5 / wszystkie) odcinki, gdzie tracisz najwięcej, ze stratą na wejściu
    i wyjściu oraz przyczynami po polsku i wskazówką: punkt i siła hamowania, puszczanie
    hamulca (trail braking), toczenie bez gazu i hamulca, prędkość w szczycie, pełny gaz,
    prędkość wyjścia, linia w szczycie. Porównanie z wybranym kierowcą albo z najszybszym na
    każdym odcinku; „pokaż na wykresie” przybliża zakręt; lista miejsc, gdzie jesteś szybszy,
  - **Import z gry** — wbudowana telemetria LMU (Ustawienia → Sterowanie → Rozgrywka →
    Telemetry Recording) zapisuje każdą sesję do `UserData/Telemetry/*.duckdb` (Twoje auto +
    setup). Przycisk „Import z gry (n)” zamienia nowe pliki na nagrania aplikacji (sesja „z gry”,
    setup automatycznie, pozycja GPS dopasowana do mapy z wcześniejszego nagrania toru) i od
    razu je analizuje. Działa też dla sesji, kiedy aplikacja nie nagrywała. Pliki w trakcie
    zapisu (sesja trwa) są pomijane, tak samo pliki bez pełnego okrążenia i sesje, które
    nagranie aplikacji pokrywa w ≥90% czasu (bez duplikatu). Gdy aplikacja nagrywała krócej niż
    gra, plik gry jest importowany — ma okrążenia, których aplikacja nie złapała. Rywale:
    plik gry ma tylko Twoje auto, ale „Klasy i auta” dokłada wszystkich kierowców z pliku
    wyników LMU (najlepszy czas, sektory, model auta); ich wykresów/linii nie ma. Wymaga `python -m pip install duckdb`. Format plików
    i tabela kluczy setupu: LMU Telemetry Lab (MIT),
  - **Linia przejazdu** — panel „LINIA” pokazuje, gdzie każdy kierowca był między krawędziami
    toru (góra = lewa, dół = prawa; krawędzie z `mTrackEdge` wszystkich aut w nagraniu).
    Po przybliżeniu odcinka mapa pokazuje ten fragment z asfaltem i prawdziwymi liniami aut.
    Czarna przerywana = **optimum z danych** (na każdym odcinku linia najszybszego tam kierowcy).
    Linii z asysty gry nie da się odczytać — pliki torów LMU (`.mas`) są zaszyfrowane.
    Starsze analizy potrzebują „Analizuj ponownie”, żeby mieć linię i krawędzie.
  - **Strefy hamowania** — H1…Hn dla zaznaczonych kierowców (dwuklik = zoom na zakręt),
  - **Brief AI** — gotowy tekst do skopiowania do Claude/ChatGPT.
- **Raport HTML** otwiera pełny raport w przeglądarce, **TinyPedal** eksportuje okrążenie
  zaznaczonego kierowcy (albo Twoje).

Ustawienia (kierowca, filtr rywali, opcje) zapisują się w `lmu_app_settings.json`.
Raporty sesji trafiają do `analysis/<nazwa pliku>/`, raport toru do `analysis/track_<tor>/`.

### Filtr toru

- **szybsi lub szybszy sektor** (domyślnie) — kierowca wchodzi, jeśli ma lepsze
  okrążenie od wybranego Twojego okrążenia **lub** któryś sektor szybszy
  o więcej niż tolerancja (domyślnie 0,15 s).
- **tylko szybsi** — wyłącznie lepsze okrążenie.
- **wszyscy** — bez filtra.

Raport toru dokłada też **Twoje najlepsze okrążenie z każdej innej sesji** (do 3, linie
„Ty · Q 31.10 21:32”; T = trening, Q = kwalifikacje, W = wyścig), także z sesji importowanych
z gry — na wykresach i mapie widać, co zmieniłeś między sesjami. Okrążenia krótsze od rekordu
kierowcy wg gry (przerwany wyjazd, dystans z poprzedniego okrążenia tuż po linii) są odrzucane.

Sektory dla starszych nagrań są wyliczane z telemetrii (0/1/2) z dokładnością
~0,2 s (5 Hz). Nowe nagrania zapisują też sektory ze scoringu LMU.

W raporcie HTML:

- wybór kierowcy (lista „Kierowca”) i checkboxy do porównania wielu,
- **zoom**: przeciągnij po wykresie, `+`/`−`, dwuklik lub **Reset zoom**,
- mapa toru z markerami `H1…Hn`, checkbox **Pokaż linie zaznaczonych kierowców**,
- tooltipy, tryb jasny/ciemny, tabele i eksport CSV.

### Nowe: opony, równość, pogoda, odtwarzanie

- Grupa **Laps** — wszystkie okrążenia sesji. *Stint & tyres*: karty stintów (średnie tempo, zmiana
  tempa na okrążenie, zużycie opon, za ile okrążeń opona dojdzie do wybranego bieżnika), wykresy
  i lista okrążeń z paliwem, temperaturą opon i warunkami. *Corner consistency*: każde okrążenie
  × każdy zakręt, kolor = strata do Twojego najlepszego przejazdu. Dane opon są tylko dla Twojego
  auta. Na wierszu toru: Twoje sesje obok siebie z warunkami.
- **Driving technique** (w grupie *Laps*, tylko Twoje auto) — trzy pomiary pod trening pedałów,
  dla każdego zakrętu ze wszystkich czystych okrążeń:
  - *Throttle lifts on exit*: odjęcia gazu na wyjściu. Pedał spada o co najmniej 10 punktów i wraca, zanim
    pełny gaz utrzyma się przez 1,5 s. Zmiany biegów i działanie TC się nie liczą.
  - *Brake release*: ile trwa puszczanie hamulca, ile razy 60% nacisku znika w 0,2 s, ile razy wciskasz
    ponownie i ile hamulca zostaje przy dużym skręcie (celuj poniżej 10%).
  - *Repeatability*: rozrzut punktu hamowania, najniższej prędkości i miejsca pełnego gazu.

  Wiersz toru pokazuje to samo dla każdej sesji, więc widać, czy trening działa. Działa też na starszych
  nagraniach.
- **▶ Replay** pod mapą toru — oba porównywane auta ruszają razem; tempo, suwak czasu, różnica
  w metrach i sekundach. Po przybliżeniu wykresu odtwarza się tylko ten zakręt.
- **Mniejsze okno i skalowanie Windows** — paski narzędzi zawijają się do drugiego wiersza, szerokie
  tabele mają poziomy pasek przewijania, a w bardzo niskim oknie najpierw znikają wykresy biegów i linii
  (wszystkie widać na pełnym ekranie). Szerokość listy sesji zmienisz, przeciągając podział; zapisuje się.
- **Pogoda** — nowe nagrania zapisują co 5 s temperaturę toru i powietrza, deszcz i mokrość toru
  (`*.weather.csv`).

---

Odczyt telemetrii **wszystkich aut** z Le Mans Ultimate: gaz, hamulec, kierownica,
bieg, RPM, prędkość, pozycja X/Z, okrążenie i dystans. Celem jest porównanie
najszybszych kierowców z kwalifikacji — kiedy hamują, kiedy wracają na gaz i gdzie
na torze to robią.

> **Status:** zweryfikowane na żywym LMU (online): shared memory działa,
> widać wszystkie auta (9–40), a **rywale `ctrl=2` mają realne, zmienne gaz/hamulec**.
> Nagrano i przeanalizowano practice, kwalifikacje i wyścig na Paul Ricard.
> Aplikacja offline, raporty HTML i brief AI działają. Do sprawdzenia zostaje
> odtwarzanie replaya (`ctrl=3`) — nie było testowane.

---

## 1. Co działa, a co jest do potwierdzenia

**Działa / zweryfikowane**

- Odczyt oficjalnej pamięci współdzielonej LMU `LMU_Data` (bez pluginów zewnętrznych).
- Tablica `SharedMemoryTelemetryData.telemInfo[104]` zawiera telemetrię **wszystkich
  aktywnych pojazdów**, nie tylko gracza.
- Na prawdziwym zrzucie z Barcelony (sesja z 44 autami) każdy pojazd miał własne
  `throttle`, `brake`, `steering`, `gear`, `rpm`, pozycję i dystans.
- Logger zapisuje wszystkie auta do `csv.gz`; analiza i raport HTML działają.
- **Na żywo w online**: 9–40 aut; rywale `ctrl=2` mają realne, zmienne
  `gaz/hamulec` (potwierdzone probe'em i nagraniami quali/wyścigu na Paul Ricard).
- Demo bez gry: `make_demo.py` + `analyze.py` (dane syntetyczne, oznaczone w raporcie).
  `make_demo.py --race --laps 28` dodaje wyścig z postojami.
- Aplikacja offline (`lmu_app.py`) i analiza po torze (`track_analysis.py`) działają.

**Do potwierdzenia**

- Czy podczas **odtwarzania replaya** tablica zawiera wszystkie auta (`mControl == 3`).
  HUD replaya LMU pokazuje inputy każdego auta, więc jest to bardzo prawdopodobne,
  ale nie testowałem tego na żywo.
- Dokładność rywali: shared memory odświeża ich dane ~5 Hz (0,2 s, ~10–15 m przy
  dużej prędkości). Delty mniejsze niż ~10–15 m traktuj jako przybliżone.
- Jeśli online/replay pokaże tylko obserwowane auto — trzeba nagrywać po jednym
  aucie, przełączając kamerę (patrz sekcja 5).

**Odrzucona ścieżka**

- Bezpośredni parser `.Vcr` offline: format jest binarny, nieudokumentowany i inny
  niż klasyczny rF2 VCR (gMotor/network log). Nie znalazłem gotowego parsera dla LMU.
  Pewna droga to **replay w grze + `record.py`**.

---

## 2. Wymagania

- Windows + Python 3.11+ (wystarczy standardowa biblioteka).
- Opcjonalnie: `pip install pillow` — wygładzone (antyaliasing) wykresy i mapy; bez niego aplikacja rysuje jak dotąd.
- LMU zainstalowane i uruchamiane **bez** działającej atrapy `lmu-spoof`.
- W LMU: `Settings → Gameplay → Enable external plugins` = włączone
  (u Ciebie w `Settings.JSON` jest już `true`).

> **Uwaga o atrapie:** `C:\soa1\local\lmu-spoof\fake\Le Mans Ultimate.exe` trzyma
> nazwę procesu, port 6397 i `LMU_Data`. Przed odpaleniem prawdziwego LMU zamknij
> spoof/GUI, inaczej gra nie wystartuje albo będzie konflikt o pamięć/port.

---

## 3. Szybki start — kwalifikacje na żywo

```powershell
cd C:\soa1\local\LMU-LoadTelemetry

# 1. diagnostyka: czy widać wszystkich i czy inputy się zmieniają?
python record.py --probe-seconds 10

# 2. nagrywanie całej sesji (Ctrl+C kończy)
python record.py --out records --hz 30

# 3. po sesji — analiza
python analyze.py records/*.csv.gz --out analysis --top 6

# 4. otwórz raport
start analysis\report.html
```

W trybie `--probe-seconds` zobaczysz tabelę:

```
id   ctrl  kierowca          gaz min/max   ham min/max   okr   best
 5      2  Jan Kowalski      0.00/1.00     0.00/0.97      12   1:34.512
```

- `ctrl`: 0 = gracz, 1 = AI, 2 = remote (online), 3 = replay.
- Kolumna `gaz min/max` / `ham min/max` pokazuje, czy wartości się zmieniają.
  Jeśli wszyscy oprócz jednego auta mają `0.00/0.00`, to w tej sesji tablica
  zawiera tylko auto obserwowane — patrz sekcja 5.

---

## 4. Replay (bez jazdy) — jak najdokładniej

Plików `.Vcr` nie da się czytać bezpośrednio (format binarny, nieudokumentowany),
więc replay **odtwarza się w grze, a aplikacja go nagrywa** jak żywą sesję:

1. W aplikacji ustaw **Hz: 100** (pasek nagrywania).
2. W LMU: **Replay** → wybierz sesję (np. kwalifikacje).
3. Przewiń na **początek** sesji, kliknij **● Nagrywaj** (F9) i puść replay w **1×**.
4. **Nie przewijaj w trakcie** (cofanie miesza okrążenia) i nie używaj przyspieszenia.
   Wystarczy, że przejedzie najszybsze okrążenie interesujących Cię kierowców.
5. **Stop** — przy włączonym „po stopie analizuj i pokaż” wynik od razu pojawi się po prawej.

Kolumna **Dane** w Wynikach pokazuje, ile próbek/s faktycznie ma okrążenie każdego
kierowcy — tak sprawdzisz, czy replay daje rywali dokładniej niż online (~5 Hz).
Czy LMU w replayu odświeża wszystkie auta częściej niż 5 Hz, nie było jeszcze sprawdzane.

> Do 31.10.2026 rejestrator zapisywał klatkę tylko przy zmianie czasu scoringu (~5 Hz),
> więc nawet własne auto miało 5 próbek/s. Teraz zapisuje każdą nową klatkę telemetrii
> (własne auto do 100 Hz). Starsze nagrania mają 5 Hz dla wszystkich.

## 5. Gdy inputy rywali są zerowe

Kolejność działań:

1. Sprawdź `--probe-seconds` w sesji online — czy `ctrl=2` ma zmienne `gaz/ham`.
2. Jeśli nie, użyj **replaya** kwalifikacji (tam gra odtwarza wszystkie auta lokalnie).
3. Jeśli replay też pokazuje tylko obserwowane auto:
   - nagrywaj po jednym kierowcy, przełączając kamerę (środkowy przycisk myszy
     w replayu pokazuje HUD inputów),
   - albo użyj wbudowanego HUD replaya do ręcznego odczytu (bez eksportu).
4. Wbudowana telemetria LMU (`.duckdb` w `UserData/Telemetry`) — według narzędzi
   czytających te pliki zawiera metadane jednego `DriverName`, czyli raczej tylko
   własne auto; nie nadaje się do rywali.

---

## 6. Co produkuje analiza

Po `python analyze.py records/plik.csv.gz --out analysis`:

| Plik | Zawartość |
|---|---|
| `analysis/report.html` | interaktywny raport: hamulec/gaz/prędkość, mapa toru, strefy hamowania, tabele |
| `analysis/best_laps.csv` | najlepsze okrążenie każdego kierowcy, strata, pokrycie |
| `analysis/braking.csv` | strefy hamowania: początek, koniec, moment gazu, Vmin, max hamulec, delty |
| `analysis/traces.csv` | przeskalowane przebiegi co `--grid` metrów (Excel / MoTeC / własne skrypty) |
| `analysis/summary.json` | podsumowanie maszynowe (kierowcy, strefy, delty) |

Raport:

- **Hamulec / Gaz / Prędkość** — przebiegi po dystansie; kolor = kierowca.
- **Mapa toru** — linia referencji pokolorowana siłą hamowania, markery `H1…Hn`.
- **Strefy hamowania** — tabela: gdzie hamuje każdy kierowca i o ile metrów
  wcześniej/później niż referencja; `Δ` hamowania ujemna = hamuje **wcześniej** (mniejszy dystans),
dodatnia = później; `Δ` gazu ujemna = wcześniej wciska gaz. Przy danych rywali ~5 Hz
(0,2 s) delty mniejsze niż ~10–15 m traktuj jako przybliżone.
- **Najlepsze okrążenia** — czasy i średnie delty.
- **Tabela danych** — wartości co 100 m (widok tabelaryczny wykresów).
- Tryb jasny/ciemny, tooltipy, legenda z filtrowaniem kierowców.

Czas okrążenia: jeśli w danych jest `mBestLapTime`, analiza używa dokładnego czasu
z gry; w przeciwnym razie różnicy `lap_start_et` (z dokładnością do próbki).
Jeśli `lap_start_et` jest zerowe (częste dla zdalnych aut), analiza wykrywa
okrążenia po `mLapNumber` i zawinięciu `lap_dist`.

---

## 7. Pliki w projekcie

| Plik | Rola |
|---|---|
| `lmu_shm.py` | mapowanie struktur LMU + czytnik `LMU_Data` (offline dump i live) |
| `record.py` | logger wszystkich aut do `records/*.csv.gz`; tryb `--probe-seconds` |
| `analyze.py` | wykrywanie okrążeń, stref hamowania, delty, CSV + HTML |
| `report_template.html` | szablon raportu (bez zewnętrznych bibliotek/CDN) |
| `make_demo.py` | syntetyczna sesja do testów bez gry |
| `docs/make_showcase.py` | bogatsze sesje syntetyczne (dwa tory, trzy klasy) do zrzutów ekranu |
| `lmu_app.py` | aplikacja desktopowa (nagrywanie, biblioteka sesji, podgląd wyników, brief AI) |
| `lmu_theme.py` | wygląd w stylu iOS (zaokrąglone karty, kapsuły, przełączniki) |
| `lmu_gamerec.py` | import nagrań wbudowanej telemetrii LMU (DuckDB) z setupem |
| `lmu_coach.py` | plan treningu: diagnoza strat w zakrętach i wskazówki |
| `lmu_engineer.py` | inżynier wyścigowy na żywo: komunikaty po okrążeniu, głos Windows (VR) |
| `lmu_briefing.py`, `lmu_briefing_ui.py` | briefing w wyścigu: różnice, sektory, inne klasy; okno i przycisk na kierownicy |
| `lmu_fuel.py` | zużycie paliwa / energii na okrążenie, stinty, kalkulator tankowania |
| `lmu_handling.py` | analiza prowadzenia: zakręty z krzywizny, balans z poślizgu opon, transfer masy, opony, prześwit |
| `lmu_setup.py` | setupy LMU: odnalezienie folderu gry, parser `.svm`, rozpoznanie nazwy, porównanie |
| `lmu_results.py` | pliki wyników LMU (XML): okrążenia i sektory wszystkich kierowców, model auta |
| `lmu_classes.py` | najlepsze czasy per klasa / auto z nagrań (cache w `analysis/_best`) |
| `lmu_view.py` | wykresy i mapa toru w aplikacji (tkinter Canvas) |
| `ai_coach.py` | generator briefu dla AI (`ai_brief.md`) |
| `track_analysis.py` | analiza po torze: 3 najlepsze okrążenia + filtr szybszych/sektorów |
| `lmu_laps.py`, `lmu_laps_ui.py` | wszystkie okrążenia: czasy zakrętów, stinty, zużycie opon, pogoda + ekrany grupy „Laps” |
| `lmu_i18n.py`, `lmu_i18n_pl.py` | polski interfejs: tłumaczenie przy wyświetlaniu i słownik |
| `lmu_strategy.py`, `lmu_strategy_ui.py` | plan wyścigu, postoje, oszczędzanie paliwa, strategia na żywo + ekrany grupy „Wyścig” |
| `vr_panel.py`, `lmu_live.py` | panele VR na żywo (osobny proces) i liczby, które pokazują |
| `lmu_vr_ui.py`, `lmu_refs.py` | okno „Panele VR”; najszybsze okrążenia, historia i okrążenie do delty (`best_laps/`) |
| `lmu_shift.py` | najlepsze obroty zmiany biegu dla auta i biegu: od najszybszych, opublikowane, z nagrań albo oszacowane |
| `lmu_shift_replays.py` | czyta powtórki gry (`.Vcr`) i liczy, przy jakich obrotach najszybsi zmieniają bieg |
| `lmu_gameapi.py` | pytania do działającej gry (tylko odczyt): czas postoju, pogoda, zapas opon |
| `lmu_work.py` | czyta nagrania w osobnych procesach o niskim priorytecie, żeby okno działało płynnie |
| `lmu_nav.py` | pięć grup i ich ekrany |
| `lmu_technique.py` | odjęcia gazu, puszczanie hamulca i powtarzalność w każdym zakręcie (Twoje auto) |
| `lmu_replay.py` | odtwarzanie dwóch okrążeń na mapie toru |
| `to_motec.py` | eksport sesji do MoTeC i2 (`.ld` + `.ldx`) |
| `tests/` | testy na danych syntetycznych: `python -m unittest discover -s tests` |
| `to_tinypedal.py` | eksport najlepszych okrążeń do TinyPedal (`.tplap`) |
| `lmu_start.py`, `lmu_paths.py`, `packaging/` | zainstalowana aplikacja Windows: start, folder danych, instalator |
| `lmu_update.py`, `lmu_update_ui.py`, `lmu_version.py` | automatyczne aktualizacje i numer wersji |
| `START_LMU_TELEMETRY.cmd` | dwuklik uruchamia aplikację |
| `records_demo/`, `analysis_demo/` | przykład/demo (dane **syntetyczne**) |

---

## 8. Szczegóły techniczne (dla przyszłych aktualizacji LMU)

LMU ma własny interfejs pamięci współdzielonej, opisany w:

```
<LMU>/Support/SharedMemoryInterface/SharedMemoryInterface.hpp
<LMU>/Support/SharedMemoryInterface/InternalsPlugin.hpp
```

Kluczowa struktura:

```cpp
struct SharedMemoryTelemetryData {
    uint8_t activeVehicles;
    uint8_t playerVehicleIdx;
    bool playerHasVehicle;
    TelemInfoV01 telemInfo[104];   // wszystkie aktywne auta
};
```

Zweryfikowane empirycznie dla **LMU 1.4200** (zrzut z 44 autami):

- `SharedMemoryObjectOut` = 324 820 B (mapowanie gry ma 327 680 B).
- `ScoringInfoV01` = 552 B; `vehScoringInfo` startuje pod `scoring + 560`,
  krok 584 B.
- `telemInfo` startuje pod `telemetry + 4`, krok 1888 B.
- `mID` w `TelemInfoV01` i `VehicleScoringInfoV01` to 4 B (mimo `long` w nagłówku).
- Pola wejściowe: `mUnfilteredThrottle`, `mUnfilteredBrake`, `mUnfilteredSteering`,
  `mGear`, `mEngineRPM`, `mLocalVel`, `mPos`, `mLapNumber`, `mLapStartET`,
  `mElapsedTime`; scoring: `mLapDist`, `mPathLateral`, `mTrackEdge`, `mBestLapTime`,
  `mLastLapTime`, `mDriverName`, `mControl`.
- Eventy `LMU_Data_HoldEvent` / `LMU_Data_DataEvent`; czytnik czeka na nową klatkę
  i wykonuje podwójny odczyt (spójność), bo `Interlocked*` są intrinsics i nie są
  eksportowane z `kernel32` na Win64.
- `Plugin Mask` = 4 w `Settings.JSON` (domyślnie 100 Hz). Logger domyślnie próbkuje
  30 Hz i pomija powtórzone klatki w pauzie.

Jeśli LMU po aktualizacji zmieni układ struktur, zweryfikuj offsety na nowym
zrzucie `LMU_Data` (np. `python lmu_shm.py plik.bin`).

---

## 9. Rozwiązywanie problemów

| Objaw | Przyczyna / rozwiązanie |
|---|---|
| `Nie moge otworzyc 'LMU_Data'` | LMU nie działa albo `Enable external plugins` jest wyłączone |
| gra traci FPS podczas nagrywania | ustaw **Hz** na 10-15; nagrywanie i tak ma niższy priorytet procesora niż gra, czyta w stałym rytmie i zwalnia, gdy gra jest w pauzie |
| `active=0` | menu/monitor/garage — wejdź na tor lub odtwórz replay |
| Wszystkie `gaz/ham` = 0 | sesja w menu; albo wersja eksponuje tylko obserwowane auto (sekcja 5) |
| Gra nie startuje | działa `lmu-spoof` (fałszywy proces, port 6397, `LMU_Data`) — zamknij go |
| `EAC Failed to get anti cheat handle` w `trace.txt` | ostrzeżenie EAC; ostatnia sesja i tak zakończyła się czysto |
| Pliki za duże | `--hz 20`, `--driver "nazwa"`, krótsze sesje |
| Brak stref hamowania | zbyt łagodne/rzadkie dane; spróbuj `--grid 1` i dłuższego nagrania |
| Krzaki w nazwach (`S�bastien`) | plik CSV jest UTF-8; otwieraj w edytorze/Excelu z UTF-8, nie CP1252 |

---

## 10. Analiza przez AI

`python ai_coach.py analysis/<sesja> --driver "Marek"` (lub `analysis/track_<tor>`) tworzy `ai_brief.md`:
tabele czasów, strefy hamowania, delty i gotowy prompt dla AI.

- AI dostaje **policzone liczby**, nie surowe 2 mln próbek — dzięki temu wnioski
  są oparte na danych, a nie zgadywane.
- Prompt wymaga wskazania konkretnych zakrętów/dystansów i oddzielenia pewnych
  wniosków od niepewnych (dane rywali ~5 Hz).
- Aplikacja ma przycisk **Brief AI** z kopiowaniem do schowka.
- Opcjonalne wysłanie do Claude API można dodać, jeśli masz `ANTHROPIC_API_KEY`;
  domyślnie wszystko zostaje lokalnie.

## Eksport do MoTeC i2

```
python to_motec.py records/plik.csv.gz                       # Twoje auto, cała sesja
python to_motec.py records/plik.csv.gz --driver "Bacon"      # rywal
```

W aplikacji: przycisk **Export to MoTeC**. Pliki trafiają do `motec/`: `.ld` (kanały, domyślnie
50 Hz, `--hz`) i `.ldx` (znaczniki okrążeń) — trzymaj je razem. Układ pliku jest według publicznych
opisów formatu i **nie był jeszcze otwarty w MoTeC i2**.

## 10a. Eksport do TinyPedal (referencja w delcie i widgecie)

`to_tinypedal.py` zamienia najlepsze okrążenie z nagrania na plik TinyPedal
Best Lap (`.tplap`): tor, klasa, czas, kierowca, auto, delta (czas vs dystans)
i telemetria co 5 m (gaz, hamulec, prędkość, kierownica, bieg).

```
python to_tinypedal.py records/plik.csv.gz                       # Twoje najlepsze okrążenie
python to_tinypedal.py records/plik.csv.gz --driver "Bacon"      # okrążenie rywala
python to_tinypedal.py records/plik.csv.gz --class LMP2_ELMS --top 3
```

Pliki trafiają do `tinypedal_laps/`. W TinyPedal: **Tools → Best Lap Manager →
Import**. Wczytane okrążenie staje się referencją dla delty i widgetu
**Best lap telemetry** (gaz/hamulec/prędkość) dla tego toru i klasy.
Twój własny rekord jest zawsze zachowany (`deltabest\personal_best`) i dalej
aktualizowany, gdy go poprawisz; wraca przyciskiem **Restore Own**. Jeśli
pobijesz wczytane okrążenie, Twoje automatycznie staje się referencją.

Uwagi:
- Rywale są próbkowani ~5 Hz (co ~10–15 m), więc punkty hamowania są
  przybliżone (interpolacja liniowa); Twoje auto zależy od `--hz` nagrywania.
- Klasa musi się zgadzać z tą w grze (`mVehicleClass`), inaczej TinyPedal
  nie dopasuje okrążenia do toru i klasy.
- Wymaga TinyPedal z gałęzią `feature/best-lap-telemetry` (Best Lap Manager).

## 10b. Co-pilot hamowania (głosowe punkty hamowania)

Przycisk **Brake co-pilot** w pasku nagrywania. Wybierz tor (albo *auto — follow the game*),
kliknij **Start co-pilot** i jedź: przed każdą strefą hamowania usłyszysz, gdzie hamować —
na podstawie najszybszego ważnego okrążenia z nagrań na tym torze (albo Twojego najlepszego).

- Komunikat = siła + tablica co 50 m + poprawka: `hard one fifty` (hamuj na 150),
  `light one fifty late` (~140 m), `medium two hundred early` (~210–220 m). Krótki beep
  oznacza dokładny punkt hamowania.
- Odległość liczona od punktu hamowania do apeksu zakrętu w okrążeniu referencyjnym. Jeśli
  nie zgadza się z tablicami na danym torze, ustaw **Board offset**.
- Wszystko jest przygotowane przed jazdą (punkty, frazy, głos wyrenderowany raz do WAV,
  cache w `copilot_audio/`). W trakcie jazdy co-pilot tylko czyta dystans i prędkość
  z `LMU_Data` i odtwarza gotowy dźwięk *(długość komunikatu + margines)* przed punktem.
- Siła z maksimum pedału, gdy okrążenie ma gęste dane (Twoje, import z gry); dla rywali
  online (~5 Hz) z maksymalnego opóźnienia.
- Okrążenia nieważne (limity toru) nigdy nie są referencją.
- Domyślnie głos angielski; po zainstalowaniu polskiego głosu (pl-PL) w Windows komunikaty
  przełączą się na polski (`mocno 150`, `lekko 150 późno`).
- **Preview lap (sound)** odtwarza komunikaty okrążenia referencyjnego bez gry.

## 10c. Brake assist — hamuj jak referencja (tylko trening offline)

Przycisk **Brake assist** w pasku nagrywania. Auto hamuje jak okrążenie referencyjne w
wybranych strefach, żeby poczuć zachowanie auta i kierownicy w zakręcie bez 40 prób.
Ty kierujesz.

- Wymaga **vJoy** (sterownik wirtualnego kontrolera, instalujesz sam):
  [BrunnerInnovation vJoy 2.2.2.0](https://github.com/BrunnerInnovation/vJoy/releases).
- Referencja = okrążenie z prawdziwym śladem pedału: Twoje okrążenia i import z gry.
  Pedały rywali online są za rzadkie (~5 Hz). Wybierz tę samą klasę auta.
- **Dodaj do mojego pedału (zalecane):** LMU → Sterowanie → Hamulec: Twój pedał zostaje
  głównym przypisaniem, oś vJoy dodajesz jako *alternatywny* hamulec (przy przypisywaniu
  użyj **Test pulse**). Pedał działa zawsze, asystent tylko dokłada.
- **Merge:** jeśli LMU ignoruje alternatywne przypisanie — hamulec tylko na vJoy i
  **Detect my brake pedal**; aplikacja wysyła max(Twój pedał, asystent). Bez uruchomionej
  aplikacji hamulec wtedy nie działa.
- Wybór stref (H1…Hn), siła (%), wyprzedzenie (ms). **Check what it would send** pokazuje
  hamowanie w strefach bez gry.
- Bezpieczeństwo: wyłączony w sesjach online, w pit lane, w replayu, poniżej 36 km/h i gdy
  gra przestaje wysyłać dane; po zatrzymaniu oś wraca do 0.

## 10d. Statystyki i miejsce na dysku (zakładka Stats)

Zakładka **Stats** (obok **Sessions**) czyta pliki wyników gry (`UserData\Log\Results`) i pokazuje wyścigi: miejsca w klasie, start → meta, strata najlepszego okrążenia do najszybszego w klasie, sektory, kontakty, kary, rekordy okrążeń per konfiguracja toru i klasa (filtry: tryb, klasa, tor). Pierwsze wczytanie trwa kilka sekund, potem działa z pamięci `analysis/_stats_cache.json`.

Podzakładka **Disk space** pokazuje, ile zajmuje telemetria w folderze aplikacji i w folderze gry, a **Review & remove…** przenosi do Kosza (z potwierdzeniem): pliki `.duckdb` gry już zaimportowane, pliki `.duckdb` bez pełnego okrążenia oraz surowe nagrania aplikacji z gotową analizą (analiza zostaje, sesja jest w bibliotece jako „analysis only”). Pliki zmienione w ostatnich 15 min i z aktywnym `.wal` są pomijane.

## 11. Fair play / bezpieczeństwo

- Narzędzie **tylko czyta** oficjalną pamięć współdzieloną LMU. Nie wstrzykuje kodu,
  nie modyfikuje gry, nie obchodzi EAC.
- Dane rywali są widoczne w replayu/HUD samej gry; używaj ich do analizy **po sesji**,
  a nie jako live-coach w trakcie wyścigu — regulaminy online mogą tego zabraniać.
- Nie publikuj cudzych nazwisk/SteamID bez potrzeby.

## Licencja

[MIT](LICENSE). Kod i składniki z innych projektów są wymienione w
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

## 12. Demo bez gry

```powershell
python make_demo.py --out records_demo
python analyze.py records_demo/*.csv.gz --out analysis_demo
start analysis_demo\report.html
```

Demo jest **syntetyczne** — raport ma żółty banner „DANE SYNTETYCZNE”.
Służy do sprawdzenia wykresów, tabel i delty bez uruchamiania LMU.

## Testy

```powershell
python -m unittest discover -s tests -p "test_core.py" -v   # ~10 s, dane syntetyczne, bez gry
python -m unittest tests.test_real_data -v                  # kilka minut, Twoje nagrania + GUI
```

`test_core` uruchamia się też na GitHubie (Actions) przy każdym pushu i PR.
`test_real_data` potrzebuje `records/` i sam się pomija, gdy ich nie ma; nagrania tylko czyta,
a po teście GUI przywraca `lmu_app_settings.json`.
