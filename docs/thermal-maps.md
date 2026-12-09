# Mappe termiche osservative

La pipeline legge esclusivamente i JSON già pubblicati dai collettori esistenti: MeteoHub/DPCN, Aeronautica Militare, Ecowitt, reti locali, MeteoNetwork e MeteoProject. Non effettua chiamate aggiuntive alle sorgenti meteo.

## Ammissibilità e qualità

- Temperatura attuale: osservazione originale con timestamp non futuro e di età massima 90 minuti.
- Minima/massima: soltanto dati riferiti al giorno civile `Europe/Rome`; SYNOP codificati su intervalli specifici non sono assimilati agli estremi giornalieri. Valori `provider_reported_daily` sono marcati come dichiarati dal provider; dati derivati da campionamento o copertura incompleta restano esplicitamente campionati.
- Siti con nome normalizzato identico e coordinate entro 250 m sono trattati come duplicati; località vicine con nomi diversi non vengono collassate.
- Coordinate fuori Sardegna e valori termici fuori dall'intervallo plausibile −30…55°C sono esclusi.

## Griglia e metodi

La griglia è UTM 32N, passo 1.000 m; il passo è solo il campionamento del prodotto e non la risoluzione meteorologica effettiva. Le celle marine sono mascherate dalla geometria regionale. L'orografia è un DTM Terrarium statico, campionato da tile Mapterhorn z9; le covariate utilizzate sono quota DEM, TPI a circa 7 km, coordinate metriche. Il TPI non forza inversioni: contribuisce alla regressione solo quando migliora la validazione.

La validazione usa blocchi spaziali da 30 km, Leave-One-Out per IDW come riferimento, e confronta IDW, lineare triangolata, kriging ordinario e regression kriging con residui IDW/kriging. Il metodo per ciascuna variabile è selezionato dal MAE spaziale del campione corrente. La validazione su una sola giornata non rappresenta una validazione attraverso regimi meteorologici; in particolare l'abilità delle minime nelle inversioni deve essere considerata preliminare.

La prima politica multi-giorno è stata fissata usando due snapshot giornalieri del repository (8 e 9 dicembre 2026), con cinque blocchi geografici e buffer di esclusione di 30 km. L'errore aggregato MAE pesato per il numero dei casi è:

| Variabile | IDW | Metodo scelto | Validazioni |
|---|---:|---:|---:|
| Temperatura attuale | 2,714°C | Regression kriging + residui IDW: 0,706°C | 328 |
| Minima | 2,330°C | Kriging ordinario: 2,140°C | 351 |
| Massima | 2,334°C | Regression kriging + residui kriging: 0,942°C | 351 |

I valori derivano da due sole date consecutive e non dimostrano prestazioni su regimi indipendenti. Il caso Bau Mandara mostra il limite sulle inversioni: con la stazione esclusa dal training spaziale, la minima osservata −3,8°C è stata stimata a +3,92°C dal metodo scelto per le minime; la regression kriging con residui kriging ha stimato −0,44°C. Non è corretto dichiarare validata la ricostruzione delle conche fredde; la mappa espone quindi il dato osservato al marker e la stima interpolata separatamente.

Un benchmark reale della valutazione IDW su tutte le celle di terra ha misurato: 1.000 m, 24.085 celle e 0,022 s; 500 m, 96.340 e 0,078 s; 250 m, 385.360 e 0,328 s; 100 m, 2.408.500 e 1,538 s. Il picco RSS del processo è stato 97 MB alla risoluzione di 100 m. Queste misure riguardano il solo lookup IDW a blocchi, non l'intera pipeline. La griglia operativa resta a 1 km: con l'attuale densità osservativa la griglia più fitta aumenta il costo e la regolarità visiva, non il dettaglio meteorologico supportato.

L'indice 0–100 è un indicatore di supporto basato su distanza, densità, freschezza, differenza di quota e provenienza degli estremi; non è una probabilità calibrata né una varianza di kriging. Le quote del sensore e del DTM sono registrate separatamente; lo scarto è diagnostico e non corregge la quota dichiarata dalla rete.

## Aggiornamento

Il workflow gira ogni 5 minuti e sui cambiamenti dei sei snapshot. Firma dati invariata: la pipeline conserva l'analisi valida senza rigenerarla. Output binario e metadati vengono sostituiti atomicamente; un errore interrompe il job prima del commit e lascia disponibile l'ultima analisi pubblicata.

## Cartografia e licenza

Attribuzione: © Mapterhorn; dati altimetrici basati prevalentemente su Copernicus DEM GLO-30, distribuito con licenza gratuita. Per i dati derivati vale l'avvertenza richiesta da Copernicus: “The organisations in charge of the Copernicus programme by law or by delegation do not incur any liability for any use of the Copernicus WorldDEM-30”. Verificare anche la pagina di attribuzione di Mapterhorn: https://mapterhorn.com/attribution.
