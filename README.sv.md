# Fluke 289-logger

[English](README.md)

![Programmet i demoläge](docs/skarmbild-sv.png)

Läser en Fluke 287/289 via IR-kabeln: visar mätvärdet live, loggar till fil på datorn och
hämtar det som är sparat i mätarens minne. Allt sparas som CSV-tabeller som öppnas i
LibreOffice Calc eller Excel.

Programmet ställer bara frågor till mätaren. Det ändrar och raderar aldrig något i den.

Provat med en Fluke 289 (V1.41) i Linux Mint. Fluke 287 och Windows är inte provade än.
Projektet har ingen koppling till Fluke Corporation.

## Komma igång i Linux (Ubuntu, Debian, Mint)

1. Ladda ner **Source code (zip)** från [senaste versionen](https://github.com/permeatfisk/fluke289-logger/releases/latest),
   packa upp den och öppna mappen.
2. Högerklicka i mappen, välj **Öppna i terminal** och installera Pythons tillbehör:

   ```bash
   sudo apt install python3-venv libxcb-cursor0
   ```

3. Ge dig själv rätt att använda serieporten (behövs bara en gång):

   ```bash
   sudo usermod -aG dialout $USER
   ```

   **Starta sedan om datorn**, annars märks inte ändringen.

4. Installera programmet:

   ```bash
   bash install-linux.sh
   ```

Det hämtar cirka 100 MB och tar några minuter. Sök sedan efter **Fluke** i startmenyn. Programmet
installeras bara för dig, i `~/.local/share/fluke289-logger`, och den nedladdade mappen kan tas
bort.

**Uppdatera:** ladda ner den nya versionen och kör `install-linux.sh` igen. Dina inställningar
finns kvar. Gör likadant om programmet slutar starta efter en systemuppgradering.

**Avinstallera:** dina loggar finns kvar, och du får frågan om inställningarna ska vara kvar.

```bash
bash ~/.local/share/fluke289-logger/uninstall-linux.sh
```

**Vill du bara prova?** Hoppa över steg 4 och kör `bash start-linux.sh`. Inget läggs i
startmenyn, och allt stannar i den nedladdade mappen.

## Komma igång i Windows

1. Installera Python från <https://www.python.org/downloads/>.
2. Ladda ner **Source code (zip)** från [senaste versionen](https://github.com/permeatfisk/fluke289-logger/releases/latest),
   packa upp den och dubbelklicka på `start-windows.bat`.

Syns ingen port behöver IR-kabelns USB-krets en drivrutin (från kabelns tillverkare).

## Använda programmet

Vill du bara titta: välj porten **Demo** och klicka på **Anslut**.

**Med mätaren:** sätt fast IR-adaptern på baksidan, slå på mätaren, välj porten (ofta
`/dev/ttyUSB0` i Linux, `COM3` eller liknande i Windows) och klicka på **Anslut**.

**Logga till datorn:** välj hur ofta ett värde ska sparas och klicka på **Starta loggning**.
Varje rad skrivs till filen direkt. Svarar mätaren inte en stund får raden status
"Inget svar", och loggningen fortsätter av sig själv när kontakten är tillbaka.

Vid **Stoppa** väljer du om loggningen ska pågå tills du stoppar den (**Manuellt**) eller sluta
av sig själv efter ett antal minuter, timmar eller rader.

**Larm:** ta fram larmet med **Inställningar → Larm → Visa larm**. Skriv en gräns vid **Under**
eller **Över** (eller båda) och kryssa i **Larm på**. Går värdet utanför blir det rött och
datorn piper var tredje sekund. Gränser kan skrivas som `11,5`, `5 mV` eller `4,7 k`. Ljudet
provas och stängs av under **Inställningar → Larm**. Byter mätaren storhet, till exempel från
volt till ohm, stängs larmet av. Larmet är tyst om kontakten med mätaren bryts, så lita inte
på det för något som är farligt.

**Hämta mätarens loggar:** fliken **Mätarens minne**, **Läs in lista**, markera en post och
klicka på **Hämta vald** eller **Spara vald som CSV**. **Spara alla till mapp** tar allt på en gång.

**Min, max och medel** räknas från senaste nollställningen; klockslaget står under Medel. Med
**Inställningar → Visning → Medelvärde → Följ diagram** gäller de i stället tiden som är vald
vid **Diagram**.

**Tema och språk:** menyn **Inställningar → Visning**. Temat byts direkt, språket
nästa gång programmet startas. Språket styr också rubrikerna i CSV-filerna.

**Ansluta av sig självt:** kryssa i **Inställningar → Anslut automatiskt vid start**, så ansluter
programmet till den port du använde senast. Loggintervall, stoppval, diagramtid och
fönstrets storlek kommer programmet alltid ihåg.

**Slippa välja fil varje gång:** kryssa i **Inställningar → Loggning → Spara loggar utan att
fråga** och välj en mapp. Filerna får namn som `fluke_2026-12-29_180000.csv`. Början på namnet
kan du ändra i samma meny. Datum och tid läggs alltid till, så att ingen gammal logg skrivs över.

### Inför långa loggningar

- Mätaren stänger av sig efter 15 minuter. Sätt Auto Off till avstängt i mätarens Setup-meny.
- Stäng av datorns viloläge.
- Snabbaste valet, 0,2 s, ger 18 000 rader i timmen. Välj ett längre intervall om du inte
  behöver se snabba förändringar.

### Bra att veta

- Värden i filerna står i grundenhet: 5,029 mV sparas som 0,005029 V.
- Vid överlast (OL) är värdet tomt och status visar OL.
- I inspelningar är en rad ett tidsavsnitt med min, max och medel. "Händelse" betyder att
  mätaren själv började en ny rad för att signalen ändrades.
- Tider från minnet kommer från mätarens egen klocka.

## Om något krånglar

| Problem | Prova |
|---|---|
| Porten syns inte | Sätt i USB-kontakten, klicka på Uppdatera |
| "Saknar behörighet" | Steg 3 ovan, och starta om datorn |
| "Mätaren svarar inte" | Är den på? Sitter adaptern rätt väg och hela vägen in? |
| Minnet går inte att läsa | Avsluta pågående inspelning och lämna menyn View Memory på mätaren |

## För den tekniskt nyfikne

- `fluke289/protocol.py` – samtalet med mätaren, `simulator.py` – låtsasmätaren,
  `worker.py` – bakgrundstråden, `gui.py`, `plot.py` och `alarm.py` – fönstret, `export.py` – CSV.
- Nytt språk: kopiera `fluke289/lang/en.json` till till exempel `de.json` i samma mapp, ändra
  `name` och `decimal` och översätt texterna till höger om kolon. Ord inom {klamrar} ska stå
  kvar. Språket dyker upp i menyn av sig självt. Testerna säger till om någon text saknas.
- Tester: `.venv/bin/python -m unittest discover -s tests`
- Felsökning: `.venv/bin/python tools/diagnos.py` läser av mätaren och skriver rapporten `tools/diagnos.txt`.
  Serienumret tas inte med, men namn och värden från sparade inspelningar gör det. Titta
  igenom filen innan du delar den.
- Livevärden följer Flukes protokollbeskrivning. Den beskriver inte hur minnet läses; det
  bygger på kartläggningen i [dmm_util](https://github.com/fvaleur/dmm_util) av Fredrik Valeur
  och [Python-versionen](https://github.com/N0ury/dmm_util) av N0ury (båda MIT-licens).

## Licens

MIT, se [LICENSE](LICENSE). Delar bygger på andra projekt, se
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).
