# Worker AROME numerico

Proxy dedicato ai 28 campi numerici già pubblicati nelle GitHub Releases. Accetta solo gli asset con tag e nome coerenti, inoltra `Range`, segue il redirect firmato verso `release-assets.githubusercontent.com` e restituisce lo stream senza bufferizzare i pacchetti. Non espone un proxy URL arbitrario.

## Deploy senza servizi a pagamento

Il worker usa solo Workers Free e `workers.dev`: nessun dominio, R2, D1 o servizio con costo viene configurato. Per il deploy continuo, nel repository dati servono:

- Secret `CLOUDFLARE_API_TOKEN`, creato con il permesso Cloudflare **Edit Cloudflare Workers** e limitato al solo account interessato.
- Repository variable `CLOUDFLARE_ACCOUNT_ID`.

Il workflow `Deploy AROME numeric proxy` esegue prima `npm test` e poi distribuisce il Worker su push a `main` o avvio manuale. Non aggiungere token al repository o ai file di configurazione. Il piano Free documenta 100.000 richieste/giorno, 10 ms CPU per richiesta, fino a 50 subrequest per invocazione e cinque Cron Trigger per account; questo Worker non usa Cron, KV o D1.

## Budget richieste AROME

Dal flusso attuale del pannello puntuale, una prima consultazione di cinque variabili può generare fino a 10 richieste Worker (cinque indici e cinque tile Range); con gli indici già nella cache del browser, un nuovo lead può richiedere fino a cinque tile Range. A regime, 100.000 richieste/giorno corrispondono quindi a un tetto teorico di circa 10.000 consultazioni fredde o 20.000 campioni a cinque variabili su lead nuovi, prima di contare traffico di altri Worker nell'account. Sono limiti aritmetici, non una previsione di utenti contemporanei: il dato reale va misurato dopo il deploy con Analytics e sessioni effettive.

## Collegamento GitHub Pages

Dopo il deploy, il workflow registra automaticamente l'URL `workers.dev` in `data/arome/numeric-proxy.json`. Il frontend legge quel piccolo file di configurazione dal repository dati e sostituisce soltanto gli URL dei pack e degli indici AROME; non serve configurare una variabile anche nel repository web. Raster, radar, satelliti e API stazioni rimangono invariati.

## Verifica

I test Node coprono allowlist, range singolo limitato, CORS e inoltro dello stream 206. Dopo il deploy verificare da un browser o da una pagina con origine GitHub Pages:

```sh
curl -i -H 'Origin: https://matteotidili.github.io' -H 'Range: bytes=0-127' \
  'https://sardegna-meteolive-arome.<account-subdomain>.workers.dev/numeric/arome-numeric-<run>/arome-t2m-<run>.pack'
```

La risposta deve essere `206` con `Content-Range`, `Accept-Ranges`, `Content-Length` e `Access-Control-Allow-Origin: https://matteotidili.github.io`. Se l'upstream ignora Range, il Worker interrompe la risposta e non finge un `206`.

## Limite operativo

La Free quota giornaliera è condivisa nell'account Cloudflare. La restrizione dei path, dei parametri, dei metodi e di Range limita gli abusi, mentre l'account quota blocca ulteriori richieste al raggiungimento del tetto. Nessun sistema Free senza storage/state condiviso consente di garantire un rate limit preciso per IP.
