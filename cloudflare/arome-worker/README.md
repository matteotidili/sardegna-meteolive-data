# AROME e archivio MTG

Il proxy numerico inoltra intervalli Range limitati agli asset AROME con tag e nome coerenti. La cache delle immagini rimane separata dai dati numerici.

Un Cron ogni cinque minuti invia lo slot UTC a una singola istanza SQLite di SatelliteArchive sul piano gratuito. Lo slot persistente e il controllo delle richieste sovrapposte impediscono doppie acquisizioni. Il coordinatore mantiene un indice dei pacchetti immutabili, prenota ogni tentativo prima della scrittura e conferma i dati dopo la risposta KV. Dopo un'interruzione controlla la chiave esatta prima di riprendere. L'inizializzazione importa i metadati esistenti una volta sola. Se la prima enumerazione fallisce, legge i metadati delle chiavi esatte dei due domini nella finestra di quattro ore. Il limite complessivo per i download è 245 secondi, con un massimo di 190 secondi per i panorami RGB e 70 per le altre immagini. Ogni orario completo viene pubblicato senza attendere gli altri.

Il catalogo EUMETView fornisce gli orari dei cinque prodotti MTG. I due domini geografici dei nuovi frame allo stesso orario vengono raggruppati entro 25 MiB. Gli arrivi tardivi occupano pacchetti aggiuntivi contenenti solo le immagini mancanti. I dati durano quattro ore e il catalogo pubblica solo gli orari comuni alle due aree. Il ritardo progressivo per gli errori WMS è di 5, 10 e 20 minuti. Le immagini confermate usano la Cache API e una scadenza browser di un'ora. Il manifest dura 30 secondi. Il fallback WMS conserva il timestamp richiesto e non viene memorizzato come acquisizione.

## Verifica UTC

Leggere /satellite-status e controllare recent e utcDays a giornata UTC conclusa. Ogni data comprende cicli, LIST, letture di riconciliazione, tentativi e scritture confermate del Cron. La voce imported indica la stima del vecchio contatore alla migrazione. Il limite di protezione è 800 scritture, l'obiettivo è restare sotto 600. Verificare anche la quota cumulata di tutti i namespace. Il workflow cloudflare-audit.yml interroga versioni e orari e, con permesso Account Analytics Read, raggruppa le operazioni per esito e codice HTTP. Confrontare dal giorno UTC precedente inclusivo al successivo esclusivo. Controllare separatamente le ultime 24 ore mobili. In assenza del permesso usare gli stessi intervalli dalla dashboard Cloudflare. I conteggi del Cron escludono le letture HTTP e il resto dell'account.

## Ripristino

Per la versione precedente del watchdog usare 8b27620d-5651-445c-9204-f6350324e0fb e ripristinare separatamente il Cron precedente. Per AROME la versione precedente è d213c718-4a99-4915-896a-d7c98ecdfcd0. Una migrazione Durable Objects può impedire il rollback diretto. In questo caso ripubblicare il sorgente precedente conservando binding, migrazione e classe esportata, sospendendo il nuovo produttore. Non eliminare namespace o pacchetti. Il vecchio lettore vede i pacchetti v2 fino alla loro scadenza e usa WMS come riserva. Preferire una correzione in avanti che mantenga la lettura v3 e lo storico. Per GitHub ripristinare solo i file interessati con nuovi commit, senza riscrivere main né i dati dei collector.

## Cache numerica

La Cache API conserva per tag e nome soltanto gli indici immutabili e gli intervalli esatti dei pacchetti richiesti. Un intervallo validato è un oggetto interno separato. Il proxy restituisce al chiamante lo stato 206 e il Content-Range originale. Le richieste If-Range, HEAD e i pacchetti interi passano direttamente alla sorgente. Gli errori e le risposte incomplete non alimentano la cache. La diagnostica HTTP X-Numeric-Cache distingue HIT e MISS senza scritture KV.
