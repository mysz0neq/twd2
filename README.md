# Techniki Wizualizacji Danych - Projekt 2

## 1. Opis projektu
Projekt polega na wizualizacji danych ze zdjęć z telefonów Apple oraz Samsung przechowywanych w podanym folderze oraz porównywaniu analiz z różnych folderów (np. od różnych osób).

## 2. Możliwości
- eksport metadanych zdjęć
- analiza palet barw zdjęć i ich wizualizacja

## 3. Opis programu:
### 3.1 Eksport metadanych zdjęć
Program występuje w dwóch wersjach: `exif_samsung.py` oraz `exif_iphone.py`. Są to dwie wersje tego samego skryptu w zależności od marki telefonu. Skrypt tworzy plik .csv, w ktorym zawierają się informacje wyciągnięte z metadanych zdjęć. (**uwaga:** współrzędne GPS są zaokrąglone z dokładnością do 100m)

### 3.2 Analiza palet barw zdjęć
Program wykorzystuje algorytm K-means w trzech etapach:
1. W pierwszej kolejności każde ze zdjęć, niebędących zrzutem ekranu, zostaje zmniejszone do rozmiaru 300x300 oraz przekonwertowane z RGB do CIELAB. Algorytm K-means znajduje K barw dominujących w obrazie.
2. Każda z palet odnalezionych w poprzedniej sekcji zostaje przetworzona przez kolejny algorytm K-means z użyciem wag (uzyskanych poprzez zliczenie wystąpień każdej z barw w danym zdjęciu). W ten sposób zostaje wyselekcjonowany zbiór kolorów występujących w pełnej galerii. Dzięki temu zmniejszamy przestrzeń barw z wielu milionów do zadanej przez parametr `LICZBA_KOLOROW`.
3. Każda z palet z punktu pierwszego zostaje zakodowana według kolorów wyselekcjonowanych w punkcie 2. Każdy z kolorów zostaje ponownie zważony i w takiej formie trafia do trzeciego algorytmu K-means, który selekcjonuje najczęściej występujące palety barw w całym zbiorze.

Na zakończenie palety są eksportowane do pliku .csv po pewnych przekształceniach: oryginalna macierz `(LICZBA_PALET,K2,3)` jest w pierwszej kolejności transponowana do `(LICZBA_PALET,3,K2)`, a następnie łączona do `(LICZBA_PALET*3,K2)`. Jest to konieczne aby dało się zdekodować wartości `LICZBA_PALET` i `K2` z samego pliku .csv i jednocześnie (zgodnie z wymaganiami `np.savetxt`) zapisać macierz dwuwymiarową.

### 3.3 Wizualizacja danych
Program wczytuje plik .csv w formacie opisanym w poprzednim punkcie. Przedstawia uzyskane palety w postaci siatki w przybliżeniu kwadratowej.

## 4. TODO:
- wizualizacja palet barw
- dashboard reprezentujący wszystkie wizualizacje w sposób interaktywny


*Projekt stworzony w ramach przedmiotu Techniki Wizualizacji Danych przez studentów trzeciego semestru Inżynierii i analizy danych na wydziale Matematyki i Nauk Informacyjnych Politechniki Warszawskiej.*
