# Worker AROME e archivio satellitare

Il Worker `sardegna-meteolive-arome` gestisce il proxy numerico AROME e l’archivio dei sei prodotti satellitari. Il proxy accetta solo gli asset con tag e nome coerenti, inoltra `Range`, segue il redirect firmato verso `release-assets.githubusercontent.com` e restituisce lo stream senza bufferizzare i pacchetti. Non espone un proxy URL arbitrario.

## Archivio satellitare KV

Il Cron interroga ogni cinque minuti il catalogo WMS EUMETView e acquisisce solo i frame mancanti per questi prodotti: MTG Visibile HD, MTG Infrarosso HD, MTG Sandwich RGB, MTG GeoColour RGB, MTG Cloud Type RGB e RDT – Celle temporalesche. Risoluzione, formato, trasparenze, georeferenziazione e cadenza seguono i layer sorgente. L’archivio mantiene disponibili le ultime tre ore; i pacchetti hanno scadenza KV automatica a quattro ore.

I pacchetti nuovi sono archiviati con chiavi `sat/v2/<regione>/<timestamp>.smpk`. Ogni acquisizione cerca prima con il prefisso `sat/v2/`, cioè lo stesso usato per la scrittura. Il prefisso `sat/v1/` è consultato separatamente solo per applicare gradualmente la scadenza automatica ai vecchi frame; il Worker non cancella esplicitamente le chiavi. Se tutti i prodotti del frame sono già presenti nel pacchetto, il Worker salta i WMS GetMap e non riscrive né il pacchetto né il contatore giornaliero.

Il budget applicativo ferma le nuove scritture quando la stima raggiunge 600 al giorno, lasciando il 40% del limite Free di 1.000 libero; il contatore include pacchetti, aggiornamenti TTL e scritture fallite già riservate. Le 100 operazioni successive al tetto applicativo costituiscono margine aggiuntivo per acquisizioni concorrenti. Il contatore viene scritto una sola volta quando un’acquisizione produce effettivamente scritture, non ad ogni passaggio del Cron. Il Worker lascia cinque subrequest di margine rispetto al limite di 50 per invocazione e limita l’archivio a 650 MiB, lasciando oltre il 30% della capacità di storage inutilizzata. Il Cron esegue due richieste KV di listing ogni cinque minuti (576 al giorno, circa il 58% del limite Free di 1.000); le letture puntuali restano ampiamente sotto il limite Free di 100.000 al giorno nel profilo di acquisizione previsto. La quota effettiva dell’account va comunque controllata in Cloudflare Analytics.

Le risposte dei frame includono `X-Satellite-Cache` (`HIT`/`MISS`) e `X-Satellite-Source` (`kv`, `eumetsat-fallback` o `eumetsat-error`). Un frame archiviato viene restituito direttamente da KV; su un miss il Worker inoltra la richiesta al WMS e restituisce lo stream senza redirect del browser verso EUMETSAT. L’header `X-Satellite-Frame` identifica il timestamp servito. Il fallback evita il bypass browser/CORS, ma non equivale a un hit KV e può avere la latenza del WMS.

L’endpoint di sola lettura `/satellite-status` restituisce conteggi dei pacchetti per area, prodotti nei metadati, estremi temporali, byte stimati dallo storage e contatore giornaliero. Usa due richieste di listing e una lettura KV soltanto se i metadati del contatore non sono disponibili; non scrive chiavi. Le esecuzioni Cron producono inoltre una riga di log JSON con timestamp pianificato, frame acquisiti, scritture stimate, byte e subrequest oppure l’errore.

Il frontend usa `GET /satellite-manifest` per leggere la timeline dai metadati KV, con una sola operazione di listing al cache miss; la risposta è riutilizzata per 30 secondi tramite la cache edge del Worker e in memoria nel client. Il manifest include solo timestamp archiviati in entrambe le aree e nell’ultima finestra di tre ore. L’apertura dei prodotti non interroga il catalogo GetCapabilities di EUMETSAT; i ritagli ad alta definizione passano dal proxy limitato `/satellite-detail`.

## Deploy senza servizi a pagamento

Il worker usa solo Workers Free e `workers.dev`: nessun dominio, R2, D1 o servizio con costo viene configurato. Per il deploy continuo, nel repository dati servono:

- Secret `CLOUDFLARE_API_TOKEN`, creato con il permesso Cloudflare **Edit Cloudflare Workers** e limitato al solo account interessato.
- Repository variable `CLOUDFLARE_ACCOUNT_ID`.

Il workflow `Deploy AROME numeric proxy` esegue prima `npm test` e poi distribuisce il Worker su push a `main` o avvio manuale. Non aggiungere token al repository o ai file di configurazione. Il piano Free documenta 100.000 richieste Worker al giorno e fino a 50 subrequest per invocazione; i limiti KV Free documentati sono 100.000 letture, 1.000 scritture, 1.000 listing al giorno e 1 GB per namespace. L’archivio usa solo il namespace KV esistente `SATELLITE_FRAMES`; le scadenze TTL non consumano operazioni delete. Riferimenti aggiornati: [limiti Workers KV](https://developers.cloudflare.com/kv/platform/limits/), [prezzi KV](https://developers.cloudflare.com/kv/platform/pricing/), [Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/).

## Budget richieste AROME

Dal flusso attuale del pannello puntuale, una prima consultazione di cinque variabili può generare fino a 10 richieste Worker (cinque indici e cinque tile Range); con gli indici già nella cache del browser, un nuovo lead può richiedere fino a cinque tile Range. A regime, 100.000 richieste/giorno corrispondono quindi a un tetto teorico di circa 10.000 consultazioni fredde o 20.000 campioni a cinque variabili su lead nuovi, prima di contare traffico di altri Worker nell'account. Sono limiti aritmetici, non una previsione di utenti contemporanei: il dato reale va misurato dopo il deploy con Analytics e sessioni effettive.

## Collegamento GitHub Pages

Dopo il deploy, il workflow registra automaticamente l’URL `workers.dev` in `data/arome/numeric-proxy.json`. Il frontend legge quel piccolo file di configurazione dal repository dati e sostituisce soltanto gli URL dei pack e degli indici AROME; non serve configurare una variabile anche nel repository web. Raster, radar, satelliti e API stazioni rimangono invariati.

## Verifica

I test Node coprono il proxy numerico e l’archivio satellitare. In particolare verificano i sei prodotti, il prefisso di ricerca `sat/v2/`, i conteggi quota, gli errori di scrittura e che una seconda acquisizione degli stessi frame non effettui richieste WMS né scritture KV ridondanti. Dopo il deploy verificare da un browser o da una pagina con origine GitHub Pages:

```sh
curl -i -H 'Origin: https://matteotidili.github.io' -H 'Range: bytes=0-127' \
  'https://sardegna-meteolive-arome.<account-subdomain>.workers.dev/numeric/arome-numeric-<run>/arome-t2m-<run>.pack'
```

La risposta deve essere `206` con `Content-Range`, `Accept-Ranges`, `Content-Length` e `Access-Control-Allow-Origin: https://matteotidili.github.io`. Se l'upstream ignora Range, il Worker interrompe la risposta e non finge un `206`.

Per il satellite, verificare `GET /satellite-status`, `GET /satellite-manifest` e chiamare un timestamp recente con `Origin: https://matteotidili.github.io`. `X-Satellite-Source: kv` conferma che il frame era archiviato; `eumetsat-fallback` segnala che l’origine è stata interrogata in quella richiesta. `X-Satellite-Manifest-Source` distingue `kv-metadata` da `edge-cache`. Un HTTP 200 da solo non prova un hit.

## Limite operativo

La Free quota giornaliera è condivisa nell'account Cloudflare. La restrizione dei path, dei parametri, dei metodi e di Range limita gli abusi, mentre l'account quota blocca ulteriori richieste al raggiungimento del tetto. Nessun sistema Free senza storage/state condiviso consente di garantire un rate limit preciso per IP.
