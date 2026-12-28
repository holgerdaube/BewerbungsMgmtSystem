# Inhaltsregeln für den Basis-CV aus dem Profil

Ziel: ein Lebenslauf, den Bewerbermanagementsysteme fehlerfrei in Felder zerlegen und ein Mensch gern liest. Das Backend sorgt für Aufbau, Überschriften, Datumsformat und Fußzeile. Hier steht, was du inhaltlich lieferst.

## Allgemein

- Alles ist **Material aus den Profildaten**. Keine Zahl, kein Ergebnis, kein Skill, keine Sprache und kein Sprachniveau ergänzen, die nicht in den Daten stehen. Kürzen, ordnen, umformulieren, übersetzen ist erlaubt.
- Die ganze Ausgabe steht in der Zielsprache, Portugiesisch in der europäischen Form (nicht brasilianisch). Ausnahmen: Jobtitel (siehe unten), Fachbegriffe, Werkzeug- und Produktnamen bleiben im Original, allgemeine Begriffe werden übersetzt.
- Keine Tabulatoren und keine Steuerzeichen in Texten.
- Nach Möglichkeit Begriffe so schreiben, wie sie in den Daten stehen (Recruiter suchen wörtlich). Eine Abkürzung einmal ausschreiben: „Customer Success Management (CSM)“.

## Profil (`profil`)

- 3 bis 5 Zeilen Fließtext, höchstens 900 Zeichen, in der Zielsprache, ohne Aufzählung und ohne „Ich“.
- Quelle: Positionierung und Headline.
- Inhalt in dieser Reihenfolge: Rolle, Jahre Erfahrung, Branche, Scope-Zahlen (Team, Budget, Umsatz, Regionen), 3 bis 5 Kernbegriffe aus den Skills.
- **Jahre Erfahrung immer aus dem frühesten Beginn einer Berufsstation** errechnen, über alle Stationen und Tätigkeiten hinweg (heutiges Jahr minus Beginnjahr, abgerundet auf eine runde Angabe wie „über 15 Jahre“). Diese Gesamtzahl steht im ersten Satz. Eine Jahresangabe aus Positionierung oder Headline (zum Beispiel „fünf Jahre Paketzustellung“) ersetzt sie nie; sie darf höchstens danach als Teilangabe folgen. Keine Berufsjahre nennen, wenn kein Beginn lesbar ist.
- Scope-Zahlen nur, wenn sie in Positionierung oder Beschreibungen stehen.

## Bullets (`stationen[].bullets`)

- Quelle ist ausschließlich die `beschreibung` der jeweiligen Station (und die Positionierung für Zahlen, die dort stehen). **Ohne Beschreibung keine Bullets**, auch nicht aus dem Titel abgeleitet.
- Aufbau: Tätigkeit, dann Ergebnis und Mittel. Ist das Ergebnis mit Zahl belegt, nach der Google-XYZ-Formel formulieren („Erreichte X, gemessen an Y, indem Z“). Details und Beispiele: `.claude/skills/cv-job-match/references/xyz-formula.md`. Ist keine Zahl belegt, trotzdem Tätigkeit plus Ergebnis plus Mittel, ohne Zahl.
- Form der Tätigkeit je Zielsprache, in allen Bullets eines Lebenslaufs gleich:

  | Sprache | Form | Beispiel |
  |---|---|---|
  | DE | Verb im Präteritum, ohne „Ich“ | „Steigerte den Umsatz um 20 % durch …“ |
  | EN | Verb in der einfachen Vergangenheit | „Increased revenue by 20% by …“ |
  | FR | Nominalstil | „Augmentation du chiffre d'affaires de 20 % grâce à …“ |
  | IT | Nominalstil | „Aumento del fatturato del 20 % grazie a …“ |
  | ES | Nominalstil | „Aumento de la facturación en un 20 % mediante …“ |
  | PT | Nominalstil | „Aumento da faturação em 20 % através de …“ |

  In FR, IT, ES und PT nie eine konjugierte Verbform in der dritten Person, vor allem kein Passé simple, Passato remoto oder Pretérito („Consegnò“, „Gestionó“): Das klingt dort wie ein Roman, nicht wie ein Lebenslauf.
- **Ein Bullet sagt nie mehr als die Beschreibung.** Jede Teilaussage muss dort stehen. Nicht ergänzen: Eigenschaften und Wertungen („pünktlich“, „zuverlässig“, „vollständig“, „erfolgreich“, „effizient“), Ergebnisse und Wirkungen („garantendo contatti positivi“, „was die Kundenzufriedenheit erhöhte“) und Abrundungen mit „mit“, „durch“, „unter Einhaltung“ („nel rispetto dei tempi di consegna“), die nicht in der Beschreibung stehen. Eigenschaften aus der Positionierung gehören ins Profil, nie in die Bullets einer Station. Ein kurzer Bullet ist richtig, wenn die Beschreibung kurz ist („Supporto alle operazioni di inventario“).
- **Prüfe vor dem Abgeben jeden Bullet:** Welche Wörter der Beschreibung belegen jede Teilaussage? Was keinen Beleg hat, streichen.
- **Jede Ziffernfolge** in Bullets und Profil muss in den Quelldaten vorkommen (Beschreibung der Station, Positionierung, Headline). Das Backend prüft das und meldet Funde als Hinweis.
- **Eine Aussage je Bullet.** Nennt die Beschreibung mehrere Tätigkeiten oder Ergebnisse, bekommt jede einen eigenen Bullet. Nie mehrere mit Komma oder „und“ in einem Bullet zusammenfassen („Waren kommissioniert, eingelagert und bei der Inventur unterstützt“ sind drei Bullets). Umgekehrt bleibt zusammen, was zu einer Aussage gehört: Eine Zahl oder ein Mittel bleibt im Bullet der Tätigkeit, die sie beziffert („Stellte rund 150 Sendungen täglich auf einer festen Tour zu“ ist ein Bullet).
- Ein Bullet höchstens 300 Zeichen. Kein Punkt am Ende, in allen Sprachen (das Backend entfernt ihn sonst).
- **Höchstzahl** nach Alter der Station (Beginn). Gibt die Beschreibung weniger Aussagen her, entsprechend weniger Bullets; nie mit erfundenen auffüllen.
  - die jüngsten 2 bis 3 Stationen: bis zu 6 Bullets
  - ältere Stationen: bis zu 3 Bullets, bei mehr Aussagen die wichtigsten
  - Beginn mehr als 15 Jahre zurück: genau 1 Bullet, die wichtigste Aussage
- Jede Station **mit** Beschreibung bekommt mindestens 1 Bullet. Grund: Endet eine Station mit ihrem Titel direkt vor der
  nächsten Firmenzeile, ordnen Portale wie Workday den Titel leicht der falschen Station zu.
- Skills, die in den Skills des Nutzers stehen und in einer Station tatsächlich Thema der Beschreibung sind, dürfen dort in den Bullets vorkommen (so entsteht „Erfahrung je Skill“). Nie einen Skill in eine Station schreiben, die ihn nicht erwähnt.

## Titel (`titel_zusatz`)

- Der Titel kommt aus der Datenbank und bleibt im Original.
- `titel_zusatz` füllen nur, wenn der Titel weder in der Zielsprache noch Englisch ist (englische Konzerntitel bleiben ohne Zusatz). Dann steht dort die gängige Übersetzung in der Zielsprache, das Backend setzt sie in Klammern dahinter. Sonst leer.

## Zertifikate (`zertifikate[].zusatz`)

- Name, Aussteller und Jahr kommen aus der Datenbank und bleiben im Original.
- `zusatz` wie `titel_zusatz`: nur, wenn der Name weder in der Zielsprache noch Englisch ist. Dann die gängige Bezeichnung in der Zielsprache, das Backend setzt sie in Klammern dahinter („Staplerschein (Patentino per carrelli elevatori)“). Steht dieselbe Sache auch in `kenntnisse`, dieselbe Übersetzung verwenden. Sonst leer oder den Eintrag weglassen.
- Eigennamen von Zertifikaten (PMP, ITIL, AWS Certified …) bekommen keinen Zusatz.

## Firmenbeschreibung (`firmenbeschreibung`)

- Nur, wenn die Beschreibung der Station die Firma selbst beschreibt (Branche, Größe, Geschäft). Eine Zeile, in der Zielsprache. Sonst leer.
- Keine Firmenbeschreibung aus Vorwissen über die Firma.

## Ausbildung (`ausbildung[].entsprechung`)

- Die Bezeichnung des Abschlusses bleibt, wie sie in den Daten steht.
- `entsprechung` nur, wenn **beides** gilt: Der Abschluss ist ein deutscher Abschluss aus der Tabelle unten, **und** die Zielsprache ist nicht Deutsch. Dann der Text aus der Spalte der Zielsprache, ohne Klammern (das Backend setzt sie). Sonst leer.
- Eine duale Ausbildung erkennst du an der Berufsbezeichnung (zum Beispiel „Fachkraft für …“, „Kaufmann/Kauffrau für …“, „Fachlagerist“, Geselle oder Gesellin) oder an einer Berufsschule als Institution. Die Dauer spielt keine Rolle, auch zweijährige Ausbildungen zählen.
- Andere Abschlüsse (auch ausländische) bekommen keine Entsprechung. Nie „equipollente“ (IT) oder „homologado“ (ES) schreiben, das behauptet eine förmliche Anerkennung.

| Abschluss | EN | FR | IT | ES | PT |
|---|---|---|---|---|---|
| Dipl.-Ing. (Univ.) | equivalent to MSc in Engineering | équivalent Master (Bac+5) | equivalente a Laurea magistrale | equivalente a Máster | equivalente a Mestrado |
| Dipl.-Kfm. (Univ.) | equivalent to Master in Business Administration | équivalent Master en gestion (Bac+5) | equivalente a Laurea magistrale in Economia aziendale | equivalente a Máster en ADE | equivalente a Mestrado em Gestão |
| Bachelor, Diplom (FH) | Bachelor's degree | Licence (Bac+3) | Laurea triennale | Grado | Licenciatura |
| Duale Ausbildung (IHK oder HWK, 2 bis 3,5 Jahre) | dual vocational training | formation professionnelle en alternance | formazione professionale duale | Formación Profesional Dual | formação profissional dual |
| Abitur | university entrance qualification | équivalent baccalauréat | equivalente al diploma di maturità | equivalente al Bachillerato | equivalente ao ensino secundário |

## Kenntnisse (`kenntnisse`)

- Höchstens 6 Kategorien, je höchstens 8 Einträge. Kategoriename in der Zielsprache, kurz (zum Beispiel Führung, Vertrieb, Werkzeuge).
- Die stärksten Skills zuerst: die, die in den Beschreibungen der jüngsten Stationen vorkommen, dann die übrigen.
- Jeder Eintrag verweist mit `skill_id` auf einen vorhandenen Skill; `text` ist die Schreibweise im CV (Fachbegriffe und Werkzeuge im Original, allgemeine Begriffe übersetzt).
- Keine Skills erfinden, keine Sprachen hier (die stehen in `sprachen`).
- Skills ohne Platz in einer Kategorie bleiben weg; lieber weniger, dafür die passenden.

## Sprachen (`sprachen`)

- Eine Zeile je Sprache, `skill_id` verweist auf den Skill, aus dem die Sprache stammt (meist Bereich „Sprachen“ oder „Languages“).
- Format: `Sprache – Niveauwort (GER-Stufe)`, für die Muttersprache `Sprache – Muttersprache` (Wort je Sprache laut Tabelle), alles in der Zielsprache, auch der Sprachname.
- Das **Niveau** muss in den Daten stehen (`note` oder Name des Skills). Steht keines da, nur der Sprachname, ohne Niveau. Nie ein Niveau schätzen.
- Die **GER-Stufe** (A1 bis C2) nur, wenn sie in den Daten steht. Wörter wie „fließend“ oder „verhandlungssicher“ ohne Stufe bekommen keine erfundene Stufe: dann nur das Niveauwort.
- Niveauwörter aus dieser Tabelle, passend zur Stufe aus den Daten:

| Stufe | DE | EN | FR | IT | ES | PT |
|---|---|---|---|---|---|---|
| Muttersprache | Muttersprache | Native | langue maternelle | madrelingua | lengua materna | língua materna |
| C2 | verhandlungssicher | Full professional proficiency | courant | ottimo | nivel avanzado | fluente |
| C1 | fließend | Full professional proficiency | courant | avanzato | nivel avanzado | fluente |
| B2 | sehr gute Kenntnisse | Professional working proficiency | bon niveau | buono | nivel intermedio alto | bom |
| B1 | gute Kenntnisse | Limited working proficiency | niveau intermédiaire | intermedio | nivel intermedio | intermédio |
| A2 | Grundkenntnisse | Elementary | notions | base | nivel básico | básico |
| A1 | Grundkenntnisse | Elementary | notions | base | nivel básico | básico |

  Beispiele: „Englisch – verhandlungssicher (C2)“, „English – Full professional proficiency (C2)“, „Inglese – ottimo (C2)“, „Francés – nivel intermedio alto (B2)“, „Espanhol – básico (A2)“.
  Steht im Profil ein Wort ohne Stufe (zum Beispiel „fließend“), übersetze das Wort sinngemäß in die Zielsprache und lass die Klammer weg.

## Länge und Menge

| Feld | Grenze |
|---|---|
| `profil` | 3 bis 5 Zeilen, höchstens 900 Zeichen |
| Bullet | höchstens 300 Zeichen |
| Bullets je Station | eine Aussage je Bullet; höchstens: jüngste 2 bis 3 Stationen 6, ältere 3, älter als 15 Jahre genau 1; ohne Beschreibung 0 |
| `kenntnisse` | höchstens 6 Kategorien mit je höchstens 8 Einträgen |
| `firmenbeschreibung` | eine Zeile |
| `zertifikate[].zusatz` | eine Zeile |
