# BRs — nadzór pojemności Git (etap 1)
Rozszerzenie istniejącego Automation Health Audit, bez nowego agenta, bez
zmiany authority CT-01/IN-01, TR-03, LE-08 ani Release Coordinator.
## Kontrakt
- Na main obserwacja godzinowa i manualna oraz push istniejących ścieżek
  auditowych. PR uruchamia tylko testy read-only, nigdy recovery newsroomu.
- Weryfikuj dokładny SHA obserwacji. GitHub Git Trees API zwraca wielkość
  blobów bez odczytu ich treści; truncated, zła tożsamość lub błąd API
  przerywa pomiar, nigdy nie udaje zdrowia. Pokrycie obejmuje śledzone pliki
  Git, nie LFS storage, bazę danych, API quotas, Actions quotas ani liveness.
- Limit 100 MiB, progi 60% watch, 75% warning, 85% repair, 95% critical.
  Szacowanie czasu do limitu korzysta z największego dodatniego tempa
  wzrostu między dokładnym head i dostępnymi snapshotami około 1/7 dni
  wstecz; ETA <=72h podnosi warning, <=24h repair. To tylko estymacja liniowa,
  nie gwarancja. Brak bazowego pliku lub brak wzrostu nie daje ETA.
- Osobny hosted runner, ten sam SHA i run/attempt, ponownie wylicza wynik
  z GitHub API i wymaga identycznego JSON. To niezależne wykonanie, nie
  niezależna implementacja ani formalna recenzja Meta-RSI.
- Jeden otwarty incydent po warning/repair/critical, odcisk ścieżek i
  poziomów ogranicza powtórzenia. Zamykanie wyłącznie po ponownej obserwacji
  poniżej warning, z historycznym baseline i dokładnie aktualnym SHA main.
  Przy zmianie main przed tworzeniem/aktualizacją dopuszczalny jest jeden
  dodatkowy odczyt nowego SHA i identyczny odcisk zagrożenia. Ponowna zmiana
  main lub odcisku wstrzymuje mutację; artefakt pozostaje i workflow zgłasza błąd.
  Naprawa konkretnego silnika nie jest tym samym co odzyskanie pojemności.
- Brak uprawnień do modyfikacji plików, workflow dispatch, PR, merge,
  strategii, historii lub wdrażania. Weryfikator ma jedynie contents:read
  i issues:write. Raport ma plan do dalszej diagnozy, nie generuje kodu.
- Wykrycie 104850931-bajtowego ledgeru EUR/USD odtwarzane lokalnie jako
  przypadek regresyjny. Ani serializacja, ani segmentacja ledgeru nie
  wchodzą w ten PR. Nie przypisujemy naprawie statusu SUCCESS_PROVEN.
## Następne etapy
Oddzielny, recenzowany kontrakt TR-03 z migracją writerów, readerów,
append-only, ID/hash/manifest, concurrency, walidacją i rollbackiem.
Rozszerzenie Self-Healing poza newsroom i Meta-RSI wymaga osobnego
governance i niezależnej kontroli; nie poszerzamy release allowlisty.
Po merge sprawdzić realne main run IDs, artefakty i deduplikację issue;
CI nie jest dowodem produkcyjnego działania. Rollback: zwykły PR
wycofujący monitoring, bez zmian danych albo uprawnień tradingu.
