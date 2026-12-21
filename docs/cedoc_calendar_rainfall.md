# CEDOC, precipitazioni su 48, 72 e 96 ore

Il riepilogo della stazione pubblica il cumulato diretto nelle ultime 48 ore.
La scheda del pluviometro offre anche aggregati di tre e quattro giorni di
calendario, inclusa la giornata corrente parziale. Questi ultimi non sono
equivalenti a finestre mobili di 72 e 96 ore e non sono usati per tali prodotti.

La pagina ufficiale delle [precipitazioni cumulate continue](https://www.sardegnacedoc.it/idrografico/elaborazioni/421300/30964/20207)
contiene la serie cumulata numerica utilizzata dal grafico CEDOC. Il servizio
legge i valori pubblicati ai confini esatti delle finestre e ne calcola la
differenza. Non interpola valori mancanti. Verifica identificativi, continuità
al minuto, monotonia, limiti e orario locale. Per una stazione con un solo
pluviometro verifica anche la corrispondenza temporale e numerica con il
cumulato diretto di 48 ore. Le finestre che attraversano un cambio dell'ora
locale sono scartate conservativamente. La continuità della serie pubblicata
non dimostra la continuità del sensore durante eventuali periodi senza pioggia.
Il dato non viene aggiornato se i controlli falliscono. Un valore già acquisito
mantiene l'orario originale e il relativo stato di anzianità.

## Confronti del 21 dicembre 2026

Valori in mm, letti dalla serie continua ufficiale e confrontati con le 48 ore
del riepilogo della stessa stazione. Gli orari sono locali. I valori cambiano
con le nuove osservazioni.

| Stazione | Riferimento | 48 h | 72 h | 96 h |
|---|---|---:|---:|---:|
| [Cagliari RF](https://www.sardegnacedoc.it/idrografico/elaborazioni/421300/30964/20207) | 09:35 | 2,8 | 6,6 | 6,8 |
| [Sassari RF](https://www.sardegnacedoc.it/idrografico/elaborazioni/427300/33326/20207) | 09:30 | 24,2 | 74,4 | 76,2 |
| [Nuoro Farcana](https://www.sardegnacedoc.it/idrografico/elaborazioni/421600/33136/20207) | 09:48 | 11,4 | 34,8 | 34,8 |
| [Iglesias RF](https://www.sardegnacedoc.it/idrografico/elaborazioni/451800/35523/20207) | 09:50 | 12,4 | 26,6 | 30,6 |
| [Tertenia RF](https://www.sardegnacedoc.it/idrografico/elaborazioni/428000/32828/20207) | 09:50 | 0,2 | 24,4 | 25,2 |
| [Oristano Vivaio](https://www.sardegnacedoc.it/idrografico/elaborazioni/924100/70348/20207) | 09:37 | 13,0 | 50,4 | 51,0 |

I prodotti sono espressi in mm. Gli altri prodotti e le altre reti conservano
il proprio significato. L'orario di acquisizione è distinto da quello della
serie. Il riferimento temporale di ciascuna finestra è memorizzato in UTC.
