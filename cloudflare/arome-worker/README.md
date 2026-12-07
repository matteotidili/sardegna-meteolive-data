# Worker AROME e archivio satellitare

Il Worker `sardegna-meteolive-arome` gestisce il proxy numerico AROME e l’archivio dei sei prodotti satellitari. Il proxy accetta solo gli asset con tag e nome coerenti, inoltra `Range`, segue il redirect firmato verso `release-assets.githubusercontent.com` e restituisce lo stream senza bufferizzare i pacchetti. Non espone un proxy URL arbitrario.

## Archivio satellitare KV

Il Cron interroga ogni cinque minuti il catalogo WMS EUMETView e acquisisce solo i frame mancanti per questi prodotti: MTG Visibile HD, MTG Infrarosso HD, MTG Sandwich RGB, MTG GeoColour RGB, MTG Cloud Type RGB e RDT – Celle temporalesche. Risoluzione, formato, trasparenze, georeferenziazione e cadenza seguono i layer sorgente. L’archivio mantiene disponibili le ultime tre ore; i pacchetti hanno scadenza KV automatica a quattro ore.

I pacchetti nuovi sono archiviati con chiavi `sat/v2/<regione>/<timestamp>.smpk`. Ogni acquisizione cerca prima con il prefisso `sat/v2/`, cioè lo stesso usato per la scrittura. Il prefisso `sat/v1/` è consultato separatamente solo per applicare gradualmente la scadenza automatica ai vecchi frame; il Worker non cancella esplicitamente le chiavi. Se tutti i prodotti del frame sono già presenti nel pacchetto, il Worker salta i WMS GetMap e non riscrive né il pacchetto né il contatore giornaliero.

Il budget applicativo ferma le nuove scritture a 700 al giorno, pari al 70% del limite Free di 1.000; 100 operazioni sono riservate a esecuzioni concorrenti. Nel conteggio rientrano i tentativi di scrittura dei pacchetti, del contatore e dell’aggiornamento TTL dei vecchi frame, inclusi i tentativi falliti. Il contatore viene scritto una sola volta quando un’acquisizione produce effettivamente scritture, non ad ogni passaggio del Cron. Il Worker lascia inoltre cinque subrequest di margine rispetto al limite di 50 per invocazione e limita l’archivio a 650 MiB, lasciando almeno il 30% della capacità di storage inutilizzata.

## Deploy senza servizi a pagamento

Il worker usa solo Workers Free e `workers.dev`: nessun dominio, R2, D1 o servizio con costo viene configurato. Per il deploy continuo, nel repository dati servono:

- Secret `CLOUDFLARE_API_TOKEN`, creato con il permesso Cloudflare **Edit Cloudflare Workers** e limitato al solo account interessato.
- Repository variable `CLOUDFLARE_ACCOUNT_ID`.

Il workflow `Deploy AROME numeric proxy` esegue prima `npm test` e poi distribuisce il Worker su push a `main` o avvio manuale. Non aggiungere token al repository o ai file di configurazione. Il piano Free documenta 100.000 richieste/giorno, 10 ms CPU per richiesta, fino a 50 subrequest per invocazione e cinque Cron Trigger per account; il proxy AROME non usa KV o D1. L’archivio satellitare usa esclusivamente il namespace KV esistente `SATELLITE_FRAMES`, entro i limiti gratuiti e i guard-rail descritti sopra.

## Budget richieste AROME

Dal flusso attuale del pannello puntuale, una prima consultazione di cinque variabili può generare fino a 10 richieste Worker (cinque indici e cinque tile Range); con gli indici già nella cache del browser, un nuovo lead può richiedere fino a cinque tile Range. A regime, 100.000 richieste/giorno corrispondono quindi a un tetto teorico di circa 10.000 consultazioni fredde o 20.000 campioni a cinque variabili su lead nuovi, prima di contare traffico di altri Worker nell'account. Sono limiti aritmetici, non una previsione di utenti contemporanei: il dato reale va misurato dopo il deploy con Analytics e sessioni effettive.

## Collegamento GitHub Pages

Dopo il deploy, il workflow registra automaticamente l'URL `workers.dev` in `data/arome/numeric-proxy.json`. Il frontend legge quel piccolo file di configurazione dal repository dati e sostituisce soltanto gli URL dei pack e degli indici AROME; non serve configurare una variabile anche nel repository web. Raster, radar, satelliti e API stazioni rimangono invariati.

## Verifica

I test Node coprono il proxy numerico e l’archivio satellitare. In particolare verificano i sei prodotti, il prefisso di ricerca `sat/v2/`, i conteggi quota, gli errori di scrittura e che una seconda acquisizione degli stessi frame non effettui richieste WMS né scritture KV ridondanti. Dopo il deploy verificare da un browser o da una pagina con origine GitHub Pages:

```sh
curl -i -H 'Origin: https://matteotidili.github.io' -H 'Range: bytes=0-127' \
  'https://sardegna-meteolive-arome.<account-subdomain>.workers.dev/numeric/arome-numeric-<run>/arome-t2m-<run>.pack'
```

La risposta deve essere `206` con `Content-Range`, `Accept-Ranges`, `Content-Length` e `Access-Control-Allow-Origin: https://matteotidili.github.io`. Se l'upstream ignora Range, il Worker interrompe la risposta e non finge un `206`.

## Limite operativo

La Free quota giornaliera è condivisa nell'account Cloudflare. La restrizione dei path, dei parametri, dei metodi e di Range limita gli abusi, mentre l'account quota blocca ulteriori richieste al raggiungimento del tetto. Nessun sistema Free senza storage/state condiviso consente di garantire un rate limit preciso per IP.
