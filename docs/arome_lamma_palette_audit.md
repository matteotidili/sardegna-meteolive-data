# Audit delle palette AROME HD

## Versione e stato operativo

Versione configurata nella pipeline: `2026.12.11.2`. Le definizioni qui documentate si applicheranno alle nuove corse generate con questa configurazione. Il manifest pubblico verificato è ancora la corsa completa `2026-12-10T18:00:00Z`, 51/51, palette `2026.12.10.2`: i raster esistenti non vengono ricolorati e continuano a usare le definizioni dichiarate nel loro manifest.

La sorgente dei campi modellistici AROME HD è Météo-France (GRIB2 SP1/SP2/SP3, griglia 0,01°). La provenienza della palette è dichiarata separatamente per ogni scala sotto. Una palette ispirata o adattata a LaMMA non implica che il dato venga da LaMMA o che il prodotto sia scientificamente equivalente.

Riferimento ufficiale consultato: [visualizzatore LaMMA – Modelli atmosfera](https://www.lamma.toscana.it/modelli/atmo/mappe/atmosfera). Il selettore presenta temperatura a 2 m, precipitazioni accumulate su 1/3/6/12/24 h, neve su 6/24 h, vento, raffica, umidità relativa, CAPE e altri campi. Le scale LaMMA verificate in precedenti campionamenti conservano le soglie e gli RGB documentati qui; la pagina non offre equivalenti diretti per temperatura minima/massima del run, wind chill, punto di rugiada, precipitazione run-to-date 0–51 h, neve oraria o neve cumulata run-to-date.

## Inventario dei 19 prodotti

Gli RGB e le soglie sono quelli della scala collegata, riportata integralmente nella sezione successiva. Convenzione delle classi discrete: `limite inferiore < valore ≤ limite superiore`. `mm eq.` indica equivalente in acqua, numericamente corrispondente a kg m⁻² nel GRIB; non è altezza di neve fresca.

| Prodotto | Unità e finestra | Scala | Provenienza palette / equivalenza |
|---|---|---|---|
| `t2m` · Temperatura a 2 m | °C; istantaneo o diagnostica alla scadenza | `temp_lamma_2m` | `lamma-verified` — Prodotto equivalente diretto: temperatura a 2 m. Palette: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati. |
| `tminrun` · Temperatura minima | °C; Minimo dal lead 0 della corsa fino alla scadenza selezionata. | `temp_derived_lamma` | `lamma-adapted` — Adattamento cromatico della temperatura LaMMA a 2 m con soglie e RGB identici; valore rispettivamente minimo/massimo dall’inizio della corsa AROME alla scadenza. Palette: LaMMA · temperatura a 2 m (adattamento cromatico). |
| `tmaxrun` · Temperatura massima | °C; Massimo dal lead 0 della corsa fino alla scadenza selezionata. | `temp_derived_lamma` | `lamma-adapted` — Adattamento cromatico della temperatura LaMMA a 2 m con soglie e RGB identici; valore rispettivamente minimo/massimo dall’inizio della corsa AROME alla scadenza. Palette: LaMMA · temperatura a 2 m (adattamento cromatico). |
| `windchill` · Wind chill | °C; istantaneo o diagnostica alla scadenza | `temp_derived_lamma` | `lamma-adapted` — Indice apparente espresso in °C, non equivalente a temperatura dell’aria; usa le classi T2m LaMMA solo come adattamento cromatico per coerenza termica. Palette: LaMMA · temperatura a 2 m (adattamento cromatico). |
| `humidex` · Humidex | indice; istantaneo o diagnostica alla scadenza | `heat` | `custom-no-lamma-equivalent` — Indice Humidex; non presente tra i prodotti LaMMA consultati. Palette: Sardegna MeteoLive. |
| `td2m` · Punto di rugiada | °C; istantaneo o diagnostica alla scadenza | `temp_derived_lamma` | `lamma-adapted` — Temperatura di rugiada in °C, non equivalente a temperatura dell’aria; usa le classi T2m LaMMA solo come adattamento cromatico per coerenza termica. Palette: LaMMA · temperatura a 2 m (adattamento cromatico). |
| `rh2m` · Umidità relativa | %; istantaneo o diagnostica alla scadenza | `humidity_lamma_2m` | `lamma-verified` — Prodotto equivalente diretto: umidità relativa a 2 m. Palette: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati. |
| `cape` · CAPE | J/kg; istantaneo o diagnostica alla scadenza | `cape_lamma` | `lamma-verified` — Prodotto equivalente diretto: CAPE. Palette: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati. |
| `rain_1h` · Precipitazione oraria HD | mm; Totale dei contributi liquidi, solidi e graupel nell’ora precedente (mm/1 h). | `precip_lamma_1h` | `lamma-verified` — Prodotto equivalente diretto: precipitazione accumulata nell’ora precedente. Palette: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati. |
| `precip_phase` · Tipo di precipitazione | categoria; istantaneo o diagnostica alla scadenza | `phase` | `derived-diagnostic` — Classe derivata da pioggia/neve/graupel; diagnostica locale, non classificazione LaMMA. Palette: Sardegna MeteoLive · diagnostica derivata dai campi AROME. |
| `rain_acc` · Precipitazione cumulata HD | mm; Precipitazione totale dall’inizio corsa fino alla scadenza selezionata; finestra variabile con il lead. | `precip_total` | `lamma-adapted` — Le mappe LaMMA includono precipitazioni cumulate su 1/3/6/12/24 h; il campo AROME è cumulato dal run fino alla scadenza (0–51 h). Progressione cromatica adattata, soglie fisse specifiche per il cumulato run. Palette: LaMMA · progressione cromatica precipitazioni; RGB dalla legenda oraria verificata, soglie adattate al cumulato 0–51 h. |
| `snow_1h` · Neve oraria HD | mm eq.; Neve equivalente nell’ora precedente, calcolata come differenza tra accumuli consecutivi. | `snow` | `custom-no-lamma-equivalent` — Differenza tra accumuli consecutivi del campo GRIB tsnowp (kg m**-2 = mm equivalente in acqua) sull’ora precedente. LaMMA visualizza neve su finestre 6/24 h, non equivalenti a 1 h; palette custom, nessuna conversione in altezza di neve. Palette: Sardegna MeteoLive · scala custom neve equivalente in acqua. |
| `snow_acc` · Neve cumulata HD | mm eq.; Neve equivalente dall’inizio corsa fino alla scadenza selezionata; finestra variabile con il lead. | `snow_total` | `custom-no-lamma-equivalent` — Accumulo run-to-date del campo GRIB tsnowp (kg m**-2 = mm equivalente in acqua), lead 0–51 h; LaMMA mostra neve su finestre fisse 6/24 h, non equivalenti. Scala custom, nessuna conversione in altezza di neve. Palette: Sardegna MeteoLive · scala custom neve equivalente in acqua cumulata. |
| `frozen_acc` · Neve + graupel cumulati HD | mm eq.; Neve + graupel equivalenti dall’inizio corsa fino alla scadenza selezionata; finestra variabile con il lead. | `snow_total` | `custom-no-lamma-equivalent` — Somma run-to-date tsnowp + tgrp (kg m**-2 = mm equivalente in acqua di neve + graupel), lead 0–51 h; non è un prodotto LaMMA diretto. Stesse classi neve cumulata per unità/finestra comparabili. Palette: Sardegna MeteoLive · scala custom neve equivalente in acqua cumulata. |
| `wind10` · Vento a 10 m | km/h; istantaneo o diagnostica alla scadenza | `wind_lamma_10m` | `lamma-verified` — Prodotto equivalente diretto: velocità del vento a 10 m; m/s convertiti in km/h per la classificazione. Palette: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati. |
| `gust10` · Raffiche a 10 m | km/h; istantaneo o diagnostica alla scadenza | `gust_lamma_10m` | `lamma-verified` — Prodotto equivalente diretto: raffica a 10 m; m/s convertiti in km/h per la classificazione. Palette: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati. |
| `gustmaxrun` · Raffica massima a 10 m | km/h; Massimo raffica dalla partenza della corsa fino alla scadenza selezionata. | `gust_lamma_run_max` | `lamma-adapted` — Adattamento della classificazione raffica a 10 m LaMMA al massimo accumulato dalla partenza del run; non equivale alla raffica istantanea. Palette: LaMMA · scala di riferimento adattata; equivalenza non diretta. |
| `cloud_layers` · Nuvolosità | %; istantaneo o diagnostica alla scadenza | `cloud_layers` | `custom-no-lamma-equivalent` — Composita RGB di nubi basse, medie e alte; LaMMA seleziona copertura nuvolosa totale, quantità fisica diversa. Palette: Sardegna MeteoLive · RGB diagnostico derivato da copertura bassa/media/alta. |
| `sim_ir` · Satellite infrarosso simulato HD | °C; istantaneo o diagnostica alla scadenza | `ir` | `custom-no-lamma-equivalent` — Infrarosso simulato AROME; LaMMA non pubblica un prodotto modellistico di infrarosso simulato nel selettore consultato. Palette: Sardegna MeteoLive. |

## Definizioni cromatiche attive

### `temp_lamma_2m`

Modalità: `discrete` · stato: `lamma-verified` · unità dichiarata: `°C` · provenienza: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ -14) | [0, 0, 127] | #00007F |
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

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Temperatura a 2 m; classi discrete di 2°C.

### `temp_derived_lamma`

Modalità: `discrete` · stato: `lamma-adapted` · unità dichiarata: `°C` · provenienza: LaMMA · temperatura a 2 m (adattamento cromatico).

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ -14) | [0, 0, 127] | #00007F |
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

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Stesse classi e RGB della temperatura a 2 m; il prodotto visualizzato è una grandezza termica derivata, non equivalente diretto LaMMA. Adattamento cromatico. Le soglie e i colori LaMMA T2m sono condivisi per garantire coerenza a parità di °C. Wind chill e punto di rugiada non sono prodotti equivalenti nel selettore LaMMA consultato.

### `heat`

Modalità: `continuous` · stato: `custom-no-lamma-equivalent` · unità dichiarata: `come prodotto` · provenienza: Sardegna MeteoLive.

| Soglia | RGB | HEX |
|---:|---:|---|
| 24 | [65, 180, 119] | #41B477 |
| 28 | [213, 207, 57] | #D5CF39 |
| 32 | [245, 162, 42] | #F5A22A |
| 36 | [237, 106, 36] | #ED6A24 |
| 42 | [207, 43, 52] | #CF2B34 |
| 50 | [140, 29, 85] | #8C1D55 |
| 55 | [96, 28, 112] | #601C70 |

Trasparente per valori < 25. Fuori scala: clamp-to-end-color; colore overflow None. Scala meteorologica personalizzata; non verificata come convenzione LaMMA equivalente.

### `humidity_lamma_2m`

Modalità: `discrete` · stato: `lamma-verified` · unità dichiarata: `%` · provenienza: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ 20) | [255, 0, 0] | #FF0000 |
| (20, 40] | [255, 255, 0] | #FFFF00 |
| (40, 60] | [0, 255, 0] | #00FF00 |
| (60, 80] | [0, 255, 255] | #00FFFF |
| (80, 99] | [0, 120, 220] | #0078DC |
| Oltre scala (> 99) | [255, 0, 255] | #FF00FF |

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Alfa classe: 210. Classi discrete 20, 40, 60, 80 e 99%; nessuna interpolazione cromatica.

### `cape_lamma`

Modalità: `discrete` · stato: `lamma-verified` · unità dichiarata: `J/kg` · provenienza: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ 800) | [64, 255, 255] | #40FFFF |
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

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Alfa classe: 210. Classi discrete da 200 J/kg tra 800 e 3400 J/kg.

### `precip_lamma_1h`

Modalità: `discrete` · stato: `lamma-verified` · unità dichiarata: `mm/1 h` · provenienza: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ 0) | [255, 255, 255] | #FFFFFF |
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

Trasparente per valori < 0.1. Alfa classe: 210. Precipitazione totale su 1 ora; scala discreta. La palette LaMMA è stata campionata dalla legenda ufficiale.

### `phase`

Modalità: `categorical` · stato: `derived-diagnostic` · unità dichiarata: `come prodotto` · provenienza: Sardegna MeteoLive · diagnostica derivata dai campi AROME.

| Classe | RGB | HEX |
|---|---:|---|
| `1` | [30, 170, 231] | #1EAAE7 |
| `2` | [245, 245, 255] | #F5F5FF |
| `3` | [235, 120, 42] | #EB782A |
| `4` | [197, 74, 174] | #C54AAE |

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Alfa classe: 210. Classificazione diagnostica derivata dai contributi AROME di pioggia, neve e graupel; non è una categoria ufficiale LaMMA o Météo-France.

### `precip_total`

Modalità: `discrete` · stato: `lamma-adapted` · unità dichiarata: `mm eq.` · provenienza: LaMMA · progressione cromatica precipitazioni; RGB dalla legenda oraria verificata, soglie adattate al cumulato 0–51 h.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ 0) | [255, 255, 255] | #FFFFFF |
| (0, 0.1] | [160, 255, 255] | #A0FFFF |
| (0.1, 1] | [67, 195, 255] | #43C3FF |
| (1, 3] | [65, 155, 255] | #419BFF |
| (3, 7] | [65, 75, 255] | #414BFF |
| (7, 15] | [60, 188, 61] | #3CBC3D |
| (15, 30] | [255, 230, 0] | #FFE600 |
| (30, 50] | [255, 125, 0] | #FF7D00 |
| (50, 80] | [255, 0, 0] | #FF0000 |
| (80, 120] | [200, 0, 0] | #C80000 |
| (120, 175] | [212, 100, 195] | #D464C3 |
| (175, 250] | [132, 0, 148] | #840094 |
| (250, 350] | [180, 180, 180] | #B4B4B4 |
| (350, 500] | [80, 35, 0] | #502300 |
| Oltre scala (> 500) | [80, 35, 0] | #502300 |

Trasparente per valori < 0.1. Alfa classe: 210. Fuori scala: clamp-to-end-color; colore overflow [80, 35, 0]. Accumulo AROME dalla partenza del run, soglie fisse per tutti i lead fino a H+51; RGB adattati dalla progressione LaMMA, soglie non equivalenti alle finestre LaMMA. LaMMA mostra precipitazioni cumulate su finestre fisse 1, 3, 6, 12 e 24 h; AROME rappresenta un cumulato run-to-date a finestra variabile (fino a 51 h). Perciò sono adattati i colori ma non copiate le soglie orarie né dichiarata equivalenza diretta. Scala invariabile tra scadenze; zero e valori <0,1 mm trasparenti.

### `snow`

Modalità: `discrete` · stato: `custom-no-lamma-equivalent` · unità dichiarata: `mm eq.` · provenienza: Sardegna MeteoLive · scala custom neve equivalente in acqua.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ 0) | [225, 244, 255] | #E1F4FF |
| (0, 0.1] | [225, 244, 255] | #E1F4FF |
| (0.1, 0.3] | [176, 222, 255] | #B0DEFF |
| (0.3, 0.5] | [122, 190, 255] | #7ABEFF |
| (0.5, 1] | [60, 145, 235] | #3C91EB |
| (1, 2] | [35, 95, 205] | #235FCD |
| (2, 5] | [75, 55, 180] | #4B37B4 |
| (5, 10] | [142, 55, 180] | #8E37B4 |
| (10, 20] | [203, 80, 185] | #CB50B9 |
| (20, 50] | [248, 170, 220] | #F8AADC |
| Oltre scala (> 50) | [248, 170, 220] | #F8AADC |

Trasparente per valori < 0.1. Alfa classe: 210. Fuori scala: clamp-to-end-color; colore overflow [248, 170, 220]. Equivalente in acqua della neve nell’ora precedente (mm), non altezza di neve fresca. Il GRIB tsnowp è un accumulo di massa/area in kg m**-2 (numericamente mm d’acqua equivalente). La palette non converte l’equivalente in acqua in centimetri di neve. LaMMA mostra neve su 6 e 24 h, non una finestra oraria equivalente; colori custom dichiarati.

### `snow_total`

Modalità: `discrete` · stato: `custom-no-lamma-equivalent` · unità dichiarata: `mm eq.` · provenienza: Sardegna MeteoLive · scala custom neve equivalente in acqua cumulata.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ 0) | [225, 244, 255] | #E1F4FF |
| (0, 0.1] | [225, 244, 255] | #E1F4FF |
| (0.1, 1] | [176, 222, 255] | #B0DEFF |
| (1, 2] | [122, 190, 255] | #7ABEFF |
| (2, 5] | [60, 145, 235] | #3C91EB |
| (5, 10] | [35, 95, 205] | #235FCD |
| (10, 20] | [75, 55, 180] | #4B37B4 |
| (20, 40] | [142, 55, 180] | #8E37B4 |
| (40, 70] | [203, 80, 185] | #CB50B9 |
| (70, 100] | [248, 170, 220] | #F8AADC |
| (100, 150] | [220, 80, 110] | #DC506E |
| (150, 200] | [150, 25, 90] | #96195A |
| (200, 300] | [80, 20, 70] | #501446 |
| (300, 500] | [50, 30, 55] | #321E37 |
| Oltre scala (> 500) | [50, 30, 55] | #321E37 |

Trasparente per valori < 0.1. Alfa classe: 210. Fuori scala: clamp-to-end-color; colore overflow [50, 30, 55]. Equivalente in acqua cumulato dalla partenza del run (mm), soglie fisse fino a H+51; non è altezza di neve al suolo. I campi GRIB tsnowp e tgrp sono accumuli di massa/area in kg m**-2, numericamente mm di equivalente in acqua. Nessuna conversione arbitraria in cm di neve. Scala custom a soglie fisse estesa al cumulato run-to-date massimo 51 h. La neve+graupel usa la stessa famiglia cromatica e le stesse classi fisiche, con unità e finestra esplicite nel parametro.

### `wind_lamma_10m`

Modalità: `discrete` · stato: `lamma-verified` · unità dichiarata: `km/h` · provenienza: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ 0) | [240, 255, 255] | #F0FFFF |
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

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Alfa classe: 210. Velocità convertita da m/s a km/h prima della classificazione; soglie LaMMA/Beaufort.

### `gust_lamma_10m`

Modalità: `discrete` · stato: `lamma-verified` · unità dichiarata: `km/h` · provenienza: LaMMA · legenda ufficiale del prodotto equivalente, classi/RGB verificati.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ 0) | [245, 255, 255] | #F5FFFF |
| (0, 19] | [240, 255, 255] | #F0FFFF |
| (19, 30] | [0, 210, 120] | #00D278 |
| (30, 39] | [0, 160, 0] | #00A000 |
| (39, 50] | [225, 20, 0] | #E11400 |
| (50, 61] | [165, 0, 0] | #A50000 |
| (61, 74] | [255, 0, 255] | #FF00FF |
| (74, 87] | [255, 170, 255] | #FFAAFF |
| (87, 102] | [255, 150, 0] | #FF9600 |
| Oltre scala (> 102) | [249, 100, 1] | #F96401 |

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Alfa classe: 210. Raffiche convertite da m/s a km/h; classi mostrate nella legenda LaMMA.

### `gust_lamma_run_max`

Modalità: `discrete` · stato: `lamma-adapted` · unità dichiarata: `km/h` · provenienza: LaMMA · scala di riferimento adattata; equivalenza non diretta.

| Classe | RGB | HEX |
|---|---:|---|
| Sotto scala / underflow (≤ 0) | [245, 255, 255] | #F5FFFF |
| (0, 19] | [240, 255, 255] | #F0FFFF |
| (19, 30] | [0, 210, 120] | #00D278 |
| (30, 39] | [0, 160, 0] | #00A000 |
| (39, 50] | [225, 20, 0] | #E11400 |
| (50, 61] | [165, 0, 0] | #A50000 |
| (61, 74] | [255, 0, 255] | #FF00FF |
| (74, 87] | [255, 170, 255] | #FFAAFF |
| (87, 102] | [255, 150, 0] | #FF9600 |
| Oltre scala (> 102) | [249, 100, 1] | #F96401 |

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Alfa classe: 210. Classi della raffica LaMMA a 10 m adattate al massimo dall’inizio della corsa AROME. Adattamento cromatico: classi della raffica LaMMA a 10 m applicate alla raffica massima cumulata dall’avvio della corsa AROME. LaMMA non è stata verificata con questo prodotto cumulativo.

### `cloud_layers`

Modalità: `rgb-composite` · stato: `custom-no-lamma-equivalent` · unità dichiarata: `come prodotto` · provenienza: Sardegna MeteoLive · RGB diagnostico derivato da copertura bassa/media/alta.

| Canale | RGB |
|---|---:|
| low | [255, 0, 0] |
| mid | [0, 204, 0] |
| high | [0, 0, 255] |

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Alfa classe: {'formula': 'max(low,mid,high)*2.1', 'maximum': 210, 'transparent_when': 'all layer inputs invalid'}. Composita RGB custom derivata da copertura nuvolosa bassa, media e alta. Non equivalente alla copertura totale LaMMA; il colore codifica i tre livelli separatamente.

### `ir`

Modalità: `continuous` · stato: `custom-no-lamma-equivalent` · unità dichiarata: `come prodotto` · provenienza: Sardegna MeteoLive.

| Soglia | RGB | HEX |
|---:|---:|---|
| -85 | [87, 0, 143] | #57008F |
| -70 | [25, 63, 206] | #193FCE |
| -55 | [0, 167, 255] | #00A7FF |
| -40 | [47, 199, 165] | #2FC7A5 |
| -25 | [216, 228, 71] | #D8E447 |
| -10 | [246, 181, 50] | #F6B532 |
| 0 | [235, 99, 45] | #EB632D |
| 10 | [174, 58, 67] | #AE3A43 |
| 35 | [86, 91, 102] | #565B66 |

Nessuna soglia fenomeno dichiarata per la trasparenza (restano trasparenti solo i valori GRIB invalidi). Fuori scala: clamp-to-end-color; colore overflow None. Scala meteorologica personalizzata; non verificata come convenzione LaMMA equivalente.

## Verifica fisica e operativa

Nel decoder GRIB il codice verifica `stepType=accum`, `startStep=0`, `endStep=lead` e unità `kg m**-2` per `tirf`, `tsnowp` e `tgrp`. Neve oraria è la differenza non negativa tra `tsnowp` consecutivi; neve cumulata è `tsnowp`; il prodotto combinato è `tsnowp + tgrp`. L’equivalente in acqua non viene convertito in centimetri di neve al suolo.

La classificazione raster legge le stesse definizioni JSON serializzate nel manifest; la legenda riceve quindi soglie e RGB identici al renderer. I raster WebP sono scritti lossless RGBA per conservare i byte RGB. I prodotti cumulativi usano classi fisse indipendenti dal lead, trasparenza sotto 0,1 mm e colori di saturazione espliciti. La griglia, i valori numerici, i 51 lead e i campi per interrogazione puntuale non sono modificati da questa revisione.

Le palette di stazioni, mappe interpolate, radar e satelliti non sono modificate.
