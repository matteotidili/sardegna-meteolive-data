# AROME HD — confronto delle palette con le legende ufficiali LaMMA

Versione palette iniziale: `2026.12.10.2`; definizioni aggiornate: `2026.12.11.1`. Riferimento consultato il 10 dicembre 2026: [visualizzatore ufficiale LaMMA](https://www.lamma.toscana.it/modelli/atmo/mappe/atmosfera). Sono state confrontate le legende effettivamente visualizzate e i campioni RGB dei raster ufficiali; non sono stati dedotti colori da una resa approssimativa.

## Esito e perimetro

Sono state verificate e implementate le legende LaMMA di temperatura a 2 m, precipitazione totale su 1 ora, umidità relativa a 2 m, vento a 10 m, raffiche a 10 m e CAPE. LaMMA visualizza queste grandezze come classi discrete: i raster AROME e le legende usano le stesse soglie e gli stessi RGB; non viene interpolato un gradiente. Le scale sono fisse per ogni scadenza e corsa. Gli intervalli seguono `limite inferiore < valore ≤ limite superiore`; gli estremi sono gestiti con i colori indicati sotto/oltre scala.

Il confronto è tra prodotti scientificamente equivalenti, non tra griglie o modelli identici: alcune legende LaMMA verificate sono mostrate su WRF IFS (2,5 km), altre su MOLOCH IFS (1,5 km); AROME HD resta il dato di Météo-France a 0,01°. Il vento e le raffiche AROME sono convertiti da m/s a km/h prima dell’assegnazione della classe. La precipitazione AROME è il totale dell’ora precedente espresso in mm/1 h; non è stata usata la scala LaMMA di un accumulo 24 h.

Le palette precedenti sono riportate più avanti per confronto. Le palette delle stazioni, radar, satelliti e mappe interpolate non sono state modificate.

## Confronto sintetico per parametro

| Parametro AROME | Unità e periodo | Palette precedente | Legenda LaMMA verificata | Nuova definizione |
|---|---|---|---|---|
| `t2m` · Temperatura a 2 m | °C | `temp` | Temperatura a 2 m | `temp_lamma_2m` · discrete |
| `tminrun` · Temperatura minima | °C | `temp` | Non equivalente o non verificato | `temp` · continuous |
| `tmaxrun` · Temperatura massima | °C | `temp` | Non equivalente o non verificato | `temp` · continuous |
| `windchill` · Wind chill | °C | `temp` | Non equivalente o non verificato | `temp` · continuous |
| `humidex` · Humidex | indice | `heat` | Non equivalente o non verificato | `heat` · continuous |
| `td2m` · Punto di rugiada | °C | `temp` | Non equivalente o non verificato | `temp` · continuous |
| `rh2m` · Umidità relativa | % | `humidity` | Umidità relativa a 2 m | `humidity_lamma_2m` · discrete |
| `cape` · CAPE | J/kg | `cape` | CAPE | `cape_lamma` · discrete |
| `rain_1h` · Precipitazione oraria HD | Totale nell’ora precedente (mm/1 h) | `precip` | Precipitazione totale oraria | `precip_lamma_1h` · discrete |
| `precip_phase` · Tipo di precipitazione | categoria | `phase` | Non equivalente o non verificato | `phase` · categorical |
| `rain_acc` · Precipitazione cumulata HD | Dall’inizio corsa alla scadenza (mm) | `precip_total` | Non equivalente o non verificato | `precip_total` · continuous |
| `snow_1h` · Neve oraria HD | Intervallo di 1 h (mm equivalenti) | `snow` | Non equivalente o non verificato | `snow` · continuous |
| `snow_acc` · Neve cumulata HD | Dall’inizio corsa alla scadenza (mm equivalenti) | `snow_total` | Non equivalente o non verificato | `snow_total` · continuous |
| `frozen_acc` · Neve + graupel cumulati HD | Neve + graupel dall’inizio corsa (mm equivalenti) | `snow_total` | Non equivalente o non verificato | `snow_total` · continuous |
| `wind10` · Vento a 10 m | km/h | `wind` | Vento a 10 m | `wind_lamma_10m` · discrete |
| `gust10` · Raffiche a 10 m | Massimo nell’ora precedente (km/h) | `gust` | Raffica a 10 m | `gust_lamma_10m` · discrete |
| `gustmaxrun` · Raffica massima a 10 m | Massimo dall’inizio corsa (km/h) | `gust` | Non equivalente o non verificato | `gust` · continuous |
| `cloud_layers` · Nuvolosità | % | `cloud_layers` | Non equivalente o non verificato | `cloud_layers` · rgb-composite |
| `sim_ir` · Satellite infrarosso simulato HD | °C | `ir` | Non equivalente o non verificato | `ir` · continuous |

## Classi effettivamente implementate

### Temperatura a 2 m — °C

Temperatura a 2 m (t2m). Temperatura a 2 m; classi discrete di 2°C.

| Intervallo (limite inferiore < valore ≤ limite superiore) | RGB | HEX |
|---|---:|---|
| Sotto scala (≤ -14) | [0, 0, 127] | #00007F |
| (-14, -12] | [0, 0, 192] | #0000C0 |
| (-12, -10] | [20, 100, 210] | #1464D2 |
| (-10, -8] | [40, 131, 240] | #2883F0 |
| (-8, -6] | [80, 165, 245] | #50A5F5 |
| (-6, -4] | [120, 185, 250] | #78B9FA |
| (-4, -2] | [150, 210, 250] | #96D2FA |
| (-2, 0] | [180, 240, 250] | #B4F0FA |
| (0, 2] | [230, 255, 230] | #E6FFE6 |
| (2, 4] | [190, 250, 180] | #BEFAB4 |
| (4, 6] | [0, 206, 123] | #00CE7B |
| (6, 8] | [0, 170, 0] | #00AA00 |
| (8, 10] | [123, 206, 0] | #7BCE00 |
| (10, 12] | [206, 231, 0] | #CEE700 |
| (12, 14] | [255, 255, 40] | #FFFF28 |
| (14, 16] | [255, 206, 0] | #FFCE00 |
| (16, 18] | [255, 156, 0] | #FF9C00 |
| (18, 20] | [255, 99, 0] | #FF6300 |
| (20, 22] | [255, 0, 0] | #FF0000 |
| (22, 24] | [206, 0, 0] | #CE0000 |
| (24, 26] | [160, 0, 0] | #A00000 |
| (26, 28] | [131, 0, 0] | #830000 |
| (28, 30] | [105, 0, 0] | #690000 |
| (30, 32] | [255, 130, 255] | #FF82FF |
| (32, 34] | [255, 0, 255] | #FF00FF |
| (34, 36] | [156, 0, 156] | #9C009C |
| (36, 38] | [180, 181, 181] | #B4B5B5 |
| (38, 40] | [130, 131, 130] | #828382 |
| (40, 42] | [89, 53, 45] | #59352D |
| (42, 44] | [120, 80, 70] | #785046 |
| Oltre scala (> 44) | [160, 120, 110] | #A0786E |

### Precipitazione oraria HD — mm/1 h

Total Precipitation [mm/1h]. Precipitazione totale su 1 ora; scala discreta. La RGB campionati al centro dei riquadri della legenda ufficiale.

| Intervallo (limite inferiore < valore ≤ limite superiore) | RGB | HEX |
|---|---:|---|
| Sotto scala (≤ 0) | [255, 255, 255] | #FFFFFF |
| (0, 0.4] | [160, 255, 255] | #A0FFFF |
| (0.4, 0.6] | [100, 255, 255] | #64FFFF |
| (0.6, 1] | [67, 195, 255] | #43C3FF |
| (1, 3] | [65, 155, 255] | #419BFF |
| (3, 5] | [90, 100, 255] | #5A64FF |
| (5, 7] | [65, 75, 255] | #414BFF |
| (7, 10] | [60, 188, 61] | #3CBC3D |
| (10, 15] | [165, 215, 31] | #A5D71F |
| (15, 20] | [255, 230, 0] | #FFE600 |
| (20, 25] | [255, 195, 0] | #FFC300 |
| (25, 30] | [255, 125, 0] | #FF7D00 |
| (30, 40] | [255, 0, 0] | #FF0000 |
| (40, 50] | [200, 0, 0] | #C80000 |
| (50, 60] | [212, 100, 195] | #D464C3 |
| (60, 70] | [181, 25, 157] | #B5199D |
| (70, 80] | [132, 0, 148] | #840094 |
| (80, 100] | [180, 180, 180] | #B4B4B4 |
| (100, 125] | [140, 140, 140] | #8C8C8C |
| (125, 150] | [90, 90, 90] | #5A5A5A |
| (150, 175] | [50, 50, 50] | #323232 |
| (175, 200] | [165, 120, 35] | #A57823 |
| (200, 250] | [128, 82, 0] | #805200 |
| (250, 300] | [100, 50, 0] | #643200 |
| (300, 350] | [80, 35, 0] | #502300 |
| Oltre scala (> 350) | [80, 35, 0] | #502300 |

### Umidità relativa — %

2m Relative Humidity [%] + 10m Wind [kt]. Classi discrete 20, 40, 60, 80 e 99%; nessuna interpolazione cromatica.

| Intervallo (limite inferiore < valore ≤ limite superiore) | RGB | HEX |
|---|---:|---|
| Sotto scala (≤ 20) | [255, 0, 0] | #FF0000 |
| (20, 40] | [255, 255, 0] | #FFFF00 |
| (40, 60] | [0, 255, 0] | #00FF00 |
| (60, 80] | [0, 255, 255] | #00FFFF |
| (80, 99] | [0, 120, 220] | #0078DC |
| Oltre scala (> 99) | [255, 0, 255] | #FF00FF |

### Vento a 10 m — km/h

10m Wind · Beaufort classes. Velocità convertita da m/s a km/h prima della classificazione; soglie LaMMA/Beaufort.

| Intervallo (limite inferiore < valore ≤ limite superiore) | RGB | HEX |
|---|---:|---|
| Sotto scala (≤ 0) | [240, 255, 255] | #F0FFFF |
| (0, 2] | [240, 255, 255] | #F0FFFF |
| (2, 5] | [169, 220, 231] | #A9DCE7 |
| (5, 11] | [80, 165, 245] | #50A5F5 |
| (11, 19] | [0, 210, 120] | #00D278 |
| (19, 30] | [0, 160, 0] | #00A000 |
| (30, 39] | [225, 20, 0] | #E11400 |
| (39, 50] | [165, 0, 0] | #A50000 |
| (50, 61] | [255, 0, 255] | #FF00FF |
| (61, 74] | [255, 170, 255] | #FFAAFF |
| (74, 87] | [255, 150, 0] | #FF9600 |
| (87, 102] | [249, 100, 1] | #F96401 |
| Oltre scala (> 102) | [249, 100, 1] | #F96401 |

### Raffiche a 10 m — km/h

10m Wind Gust · Beaufort classes. Raffiche convertite da m/s a km/h; classi mostrate nella legenda LaMMA.

| Intervallo (limite inferiore < valore ≤ limite superiore) | RGB | HEX |
|---|---:|---|
| Sotto scala (≤ 0) | [245, 255, 255] | #F5FFFF |
| (0, 19] | [240, 255, 255] | #F0FFFF |
| (19, 30] | [0, 210, 120] | #00D278 |
| (30, 39] | [0, 160, 0] | #00A000 |
| (39, 50] | [225, 20, 0] | #E11400 |
| (50, 61] | [165, 0, 0] | #A50000 |
| (61, 74] | [255, 0, 255] | #FF00FF |
| (74, 87] | [255, 170, 255] | #FFAAFF |
| (87, 102] | [255, 150, 0] | #FF9600 |
| Oltre scala (> 102) | [249, 100, 1] | #F96401 |

### CAPE — J/kg

CAPE [J/kg]. Classi discrete da 200 J/kg tra 800 e 3400 J/kg.

| Intervallo (limite inferiore < valore ≤ limite superiore) | RGB | HEX |
|---|---:|---|
| Sotto scala (≤ 800) | [64, 255, 255] | #40FFFF |
| (800, 1000] | [64, 255, 255] | #40FFFF |
| (1000, 1200] | [64, 255, 192] | #40FFC0 |
| (1200, 1400] | [64, 255, 64] | #40FF40 |
| (1400, 1600] | [128, 255, 64] | #80FF40 |
| (1600, 1800] | [164, 255, 64] | #A4FF40 |
| (1800, 2000] | [192, 255, 64] | #C0FF40 |
| (2000, 2200] | [255, 255, 64] | #FFFF40 |
| (2200, 2400] | [255, 224, 64] | #FFE040 |
| (2400, 2600] | [255, 160, 64] | #FFA040 |
| (2600, 2800] | [255, 96, 64] | #FF6040 |
| (2800, 3000] | [255, 32, 64] | #FF2040 |
| (3000, 3200] | [255, 96, 192] | #FF60C0 |
| (3200, 3400] | [255, 160, 255] | #FFA0FF |
| Oltre scala (> 3400) | [255, 224, 252] | #FFE0FC |

## Palette Sardegna MeteoLive precedenti

Queste sono le definizioni effettivamente assegnate prima dell’intervento ai sei parametri confrontati. Erano scale continue; i valori riportati sono gli stop e i colori RGB/HEX originali.

### Temperatura a 2 m (T2m) — °C

| Soglia | RGB | HEX |
|---:|---:|---|
| -15 | [100, 20, 132] | #641484 |
| -10 | [132, 41, 186] | #8429BA |
| -7 | [113, 60, 215] | #713CD7 |
| -5 | [84, 70, 219] | #5446DB |
| -3 | [40, 82, 230] | #2852E6 |
| -1 | [36, 125, 220] | #247DDC |
| 0 | [72, 190, 223] | #48BEDF |
| 2 | [105, 216, 208] | #69D8D0 |
| 4 | [120, 205, 155] | #78CD9B |
| 6 | [130, 199, 107] | #82C76B |
| 8 | [140, 195, 60] | #8CC33C |
| 10 | [166, 207, 53] | #A6CF35 |
| 15 | [207, 221, 60] | #CFDD3C |
| 18 | [234, 233, 71] | #EAE947 |
| 20 | [255, 237, 74] | #FFED4A |
| 25 | [255, 197, 47] | #FFC52F |
| 30 | [255, 150, 38] | #FF9626 |
| 35 | [239, 48, 41] | #EF3029 |
| 37 | [233, 43, 112] | #E92B70 |
| 40 | [245, 141, 187] | #F58DBB |
| 42.5 | [249, 184, 215] | #F9B8D7 |
| 45 | [252, 224, 239] | #FCE0EF |
| 48 | [255, 244, 250] | #FFF4FA |
| 50 | [255, 255, 255] | #FFFFFF |

### Precipitazione oraria — mm

| Soglia | RGB | HEX |
|---:|---:|---|
| 0.1 | [125, 226, 255] | #7DE2FF |
| 0.5 | [45, 153, 238] | #2D99EE |
| 1 | [34, 187, 197] | #22BBC5 |
| 2 | [50, 183, 101] | #32B765 |
| 5 | [224, 213, 50] | #E0D532 |
| 10 | [242, 145, 43] | #F2912B |
| 20 | [224, 61, 52] | #E03D34 |
| 40 | [180, 42, 160] | #B42AA0 |
| 80 | [255, 132, 232] | #FF84E8 |

### Umidità relativa a 2 m — %

| Soglia | RGB | HEX |
|---:|---:|---|
| 0 | [166, 78, 56] | #A64E38 |
| 20 | [216, 142, 57] | #D88E39 |
| 40 | [232, 207, 103] | #E8CF67 |
| 60 | [145, 200, 152] | #91C898 |
| 80 | [73, 169, 192] | #49A9C0 |
| 100 | [63, 108, 203] | #3F6CCB |

### Vento a 10 m — km/h

| Soglia | RGB | HEX |
|---:|---:|---|
| 0 | [44, 118, 201] | #2C76C9 |
| 10 | [41, 169, 214] | #29A9D6 |
| 20 | [57, 191, 147] | #39BF93 |
| 30 | [134, 198, 72] | #86C648 |
| 40 | [212, 216, 59] | #D4D83B |
| 50 | [241, 190, 49] | #F1BE31 |
| 65 | [245, 140, 45] | #F58C2D |
| 80 | [233, 86, 49] | #E95631 |
| 100 | [200, 47, 80] | #C82F50 |
| 120 | [133, 37, 105] | #852569 |

### Raffiche a 10 m — km/h

| Soglia | RGB | HEX |
|---:|---:|---|
| 0 | [44, 118, 201] | #2C76C9 |
| 20 | [41, 169, 214] | #29A9D6 |
| 40 | [57, 191, 147] | #39BF93 |
| 60 | [212, 216, 59] | #D4D83B |
| 80 | [245, 140, 45] | #F58C2D |
| 100 | [233, 86, 49] | #E95631 |
| 120 | [200, 47, 80] | #C82F50 |
| 140 | [133, 37, 105] | #852569 |

### CAPE — J/kg

| Soglia | RGB | HEX |
|---:|---:|---|
| 0 | [44, 103, 190] | #2C67BE |
| 100 | [39, 177, 218] | #27B1DA |
| 250 | [47, 190, 155] | #2FBE9B |
| 500 | [103, 199, 92] | #67C75C |
| 1000 | [218, 215, 58] | #DAD73A |
| 1500 | [245, 153, 46] | #F5992E |
| 2500 | [224, 62, 54] | #E03E36 |
| 4000 | [130, 34, 134] | #822286 |

## Parametri senza un equivalente diretto verificato

Le seguenti scale AROME restano le palette precedenti, centralizzate nel medesimo JSON ma senza attribuzione a LaMMA. Sono mantenute perché non è stato verificato un prodotto con identica grandezza fisica e identica finestra temporale: min/max dalla corsa, dew point, accumuli di corsa, neve/graupel, fasi, nubi multistrato, wind chill, humidex e infrarosso simulato. I livelli termici/di vento/umidità in quota e ulteriori indici LaMMA non vengono dichiarati equivalenti quando il campo AROME corrispondente non è nel manifest corrente.

La scala per precipitazione cumulata AROME resta distinta da quella oraria: la prima accumula dalla corsa e non è stata sostituita con una legenda LaMMA 6/24 h. Anche i prodotti LaMMA citati come classi di neve 6/24 h non sono usati per rappresentare la neve oraria o l’accumulo AROME dalla corsa.

## Implementazione e rigenerazione

- `scripts/arome_palette_config.json` è la definizione versionata unica delle scale; il backend la usa per generare il raster e incorpora classi, RGB e metadati nel manifest. Il frontend disegna la legenda leggendo lo stesso manifest.
- La palette oraria AROME, incluso il PNG di compatibilità e i WebP dei parametri, viene generata con le stesse classi discrete e soglia di trasparenza sotto 0,1 mm. Codifica WebP lossless per i prodotti AROME.
- Le soglie sono indipendenti dai valori minimi/massimi del frame. L’interrogazione puntuale legge il campo numerico originale AROME; non ricava il valore dai colori. I dati numerici, le unità fisiche e la griglia 0,01° non cambiano.
- Un cambio `palette_version` invalida gli asset cromatici della corsa e forza la rigenerazione di tutti i lead della corsa completa. Il manifest completo viene pubblicato solo dopo la validazione della corsa intera, tramite l’attuale publish atomico.
- Test sintetici verificano ogni soglia/colore, l’alpha della precipitazione e l’identità dei pixel WebP lossless con il renderer. La verifica operativa della generazione completa e del deployment va riportata separatamente dall’esito dei test locali.

## Aggiornamento 11 dicembre 2026 — verifica completa del catalogo AROME

La selezione prodotti LaMMA consultata il 10 dicembre espone T2m, umidità relativa a 2 m, precipitazioni con finestre fisse 1/3/6/12/24 h, neve accumulata a 6/24 h, vento e raffica a 10 m, nuvolosità totale, pressione al livello del mare, temperature a livelli isobarici, altezza dello zero termico e diversi indici convettivi. Le scale sono applicate solo a grandezze con semantica e finestra temporale confrontabili. L’audit distingue ora ogni prodotto AROME; non restano stati `legacy-unverified` nella configurazione.

| Parametro AROME | Esito | Motivazione / trattamento |
|---|---|---|
| Temperatura a 2 m | LaMMA verificata | Scala discreta T2m LaMMA, colori e soglie del manifest. |
| Umidità relativa a 2 m | LaMMA verificata | Scala discreta RH2m LaMMA. |
| Precipitazione dell’ora precedente | LaMMA verificata | Prodotto LaMMA a 1 h; non è una cumulata su 24 h. |
| Vento a 10 m | LaMMA verificata | Classi LaMMA/Beaufort; AROME m/s convertiti in km/h prima della classe. |
| Raffica dell’ora precedente | LaMMA verificata | Classi raffica LaMMA; conversione m/s → km/h. |
| CAPE | LaMMA verificata | Classificazione discreta CAPE. |
| Minima e massima dalla partenza del run | Adattamento LaMMA | Riutilizzano la scala T2m: la variabile è un estremo temporale e LaMMA non offre questo prodotto equivalente nel selettore verificato. L’adattamento è esplicitato, non dichiarato come corrispondenza diretta. |
| Raffica massima dall’inizio del run | Adattamento LaMMA | Riutilizza la classificazione della raffica a 10 m, ma l’estremo run non equivale alla raffica istantanea LaMMA. |
| Wind chill, Humidex, punto di rugiada | Personalizzate, senza equivalente diretto | Indici o variabili non presenti come prodotti selezionabili nel catalogo LaMMA consultato. Le scale locali restano continue e meteorologicamente dedicate. |
| Precipitazione cumulata dal run | Personalizzata, senza equivalente diretto | La finestra cambia con il lead; non è equivalente alle finestre LaMMA fisse di 1/3/6/12/24 h. Non si applica una scala 24 h a tutti i lead. |
| Neve oraria | Personalizzata, senza equivalente diretto | LaMMA pubblica accumuli neve a 6 e 24 h, non un prodotto orario confrontabile. |
| Neve cumulata e neve + graupel dal run | Personalizzate, senza equivalente diretto | Finestra variabile dal run; il prodotto neve + graupel ha inoltre componenti diverse. |
| Tipo di precipitazione | Diagnostica derivata | Classi calcolate dai campi AROME di pioggia/neve/graupel; non è attribuita a LaMMA. |
| Nuvolosità bassa/media/alta | Composita RGB personalizzata | Rappresenta tre strati, mentre il prodotto selezionabile LaMMA è nuvolosità totale. I tre canali e i colori sono nel manifest. |
| Infrarosso simulato | Personalizzato, senza equivalente diretto | Campo diagnostico simulato; nessun prodotto equivalente nel catalogo modellistico LaMMA consultato. |

I parametri di temperatura minima/massima, wind chill, Humidex, punto di rugiada, precipitazioni cumulative, tipo di precipitazione, neve/graupel, raffica massima, nuvolosità e infrarosso simulato sono così classificati singolarmente: nessuno resta etichettato genericamente come legacy o non verificato. Non sono stati aggiunti prodotti o scale LaMMA non riscontrati.

La palette centralizzata è versionata `2026.12.11.1`. Il manifest serializza modalità continua/discreta/categoriale, soglie, colori, limiti fuori scala, unità e nota di provenienza; la legenda frontend legge la definizione del manifest della corsa visualizzata. La trasparenza resta gestita dal renderer: le celle senza precipitazione sono trasparenti nella mappa oraria, mentre il colore bianco è solo il campione sotto-soglia della scala. I campi numerici originali restano separati dalla resa cromatica e non vengono riscalati per adattarli ai colori.

Per il rilascio del 10 dicembre 18Z, 51/51 scadenze sono già pubblicate. Un cambio di palette non deve attivare il percorso ordinario che azzera i frame e riscarica GRIB: il workflow attuale tratta un mismatch di `palette_version` come rigenerazione completa da H+01. Prima di pubblicare una nuova palette è quindi necessario usare un percorso di recolor che riutilizzi i pack numerici esistenti, rigeneri solo i parametri cambiati e pubblichi raster e manifest in un unico bundle atomico. Questa condizione evita di dichiarare aggiornata una corsa quando i raster appartengono ancora alla palette precedente.
