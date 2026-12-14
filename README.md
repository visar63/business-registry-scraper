# New York business registration importer

This Scrapy project imports registration records from the New York Department of State's
[Active Corporations dataset](https://data.ny.gov/Economic-Development/Active-Corporations-Beginning-1800/n9v6-gdp6)
through the state's public JSON API. It stores the DOS ID, current entity name, initial
filing date, county, jurisdiction, and entity type in PostgreSQL. The source covers active
entities at publication time. It is a snapshot and does not provide a full filing history.

## Project structure

```text
business-registry-scraper/
├── .gitignore
├── README.md
├── compose.yaml              # Local PostgreSQL service and volume
├── requirements.txt         # Python dependencies
├── scrapy.cfg               # Scrapy project configuration
└── registry/
    ├── __init__.py
    ├── __main__.py          # Import command and exit status
    ├── db.py                # Table creation and page writes
    ├── proxies.py           # Optional proxy rotation
    ├── settings.py          # Crawl limits, retries, and logging
    └── spiders/
        ├── __init__.py
        └── new_york.py      # Fetching, pagination, and validation
```

## Start on Windows

Run these commands in the project folder with Python 3.11+ and PowerShell 7.4+.
Docker is optional if you already have a PostgreSQL database.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Use the original password if the database volume already exists.
$env:POSTGRES_PASSWORD = Read-Host 'Local PostgreSQL password' -MaskInput
docker compose up -d --wait
$dbPassword = [Uri]::EscapeDataString($env:POSTGRES_PASSWORD)
$env:DATABASE_URL = "postgresql://registry:${dbPassword}@127.0.0.1:55432/registry"

# Import at most three 100-row pages and print crawl logs.
.\.venv\Scripts\python.exe -m registry --page-size 100 --max-pages 3

# Inspect the saved registrations.
docker compose exec postgres psql -U registry -d registry -c 'SELECT dos_id, entity_name, filing_date FROM ny_business_registrations ORDER BY dos_id LIMIT 10;'
```

For an existing PostgreSQL database, set `DATABASE_URL` to its connection string and
skip the Docker commands. Use a dedicated database or schema. The importer creates its
table if needed, so the database user needs permission to create it on the first run,
and to select, insert and update rows on later runs. Keep credentials in environment
variables or your secret manager. For persistent logs, redirect output with `2>&1 |
Tee-Object -FilePath crawl.log` after the Python command.

## Export to CSV

With the Compose database running, use PowerShell to export all rows and columns.
The command replaces any CSV with the same name in the current directory.

```powershell
docker compose exec -T postgres psql -X -q -v ON_ERROR_STOP=1 -U registry -d registry -c 'COPY (SELECT * FROM ny_business_registrations ORDER BY dos_id) TO STDOUT WITH (FORMAT CSV, HEADER, ENCODING ''UTF8'');' > ny_business_registrations.csv
```

If you started Compose with a custom project name, use the same `-p <name>` before
`exec`. For example, `docker compose -p codex-ny-registry-demo exec -T postgres ...`.

## Pagination and recovery

- `--page-size` accepts 1 to 1000 rows, with a default of 500. `--max-pages`
  defaults to five. Set it to `0` to continue to the end of the dataset. A complete scan
  can take hours. Use a Socrata app token for larger imports.
- The API sorts IDs as **text**. Each new request asks for IDs after the last committed
  DOS ID. The importer rejects missing IDs, unknown row shapes, and IDs that arrive out of
  order. A bad page is held back in full.
- One transaction commits each page before the crawler requests the next. The DOS ID is
  the primary key. Rerunning a page updates changed fields and leaves identical rows alone.
- A successful bounded run logs `page_limit`. A scan that reaches the end logs
  `source_end`. Both exit with status `0`. Failed or interrupted runs exit nonzero.
  To continue after a failure, pass `--after-id` with the last committed ID printed
  in the run log. If a page committed just before the process stopped, replaying it is safe.
- A resumed scan is best suited to the same source snapshot. Start from the beginning
  for a monthly refresh so older IDs are revisited. Previously imported entities are
  retained if they disappear from the source. Avoid overlapping imports.

## Network configuration

Direct connections are the default. For approved egress proxies, set
`REGISTRY_PROXY_URLS` to a JSON array of HTTP CONNECT endpoints:

```powershell
$env:REGISTRY_PROXY_URLS = '["http://proxy-a.example:3128","http://proxy-b.example:3128"]'
```

Replace the examples with your own endpoints. Each new request uses the next configured
proxy. Retries keep the original proxy, and all requests share the same crawl delay and
concurrency limit. An HTTP 401, 403, or 429 ends the import. On 429 the log includes the
server's `Retry-After` header when present. Transient HTTP 5xx responses and eligible
network errors have two retries. The crawler honors `robots.txt` and verifies TLS certificates.

Set `SOCRATA_APP_TOKEN` to send an optional app token via the `X-App-Token` header.
See [Socrata's application token documentation](https://dev.socrata.com/docs/app-tokens).
Set `REGISTRY_USER_AGENT` to identify your importer and provide a contact if appropriate.

### Windows certificate verification

If the crawler reports `certificate verify failed`, give OpenSSL a bundle from the
Windows trusted root store, then rerun the crawl in the same PowerShell session.

```powershell
.\.venv\Scripts\python.exe -c "import pathlib, ssl; roots = [ssl.DER_cert_to_PEM_cert(cert) for cert, fmt, trust in ssl.enum_certificates('ROOT') if fmt == 'x509_asn' and (trust is True or '1.3.6.1.5.5.7.3.1' in trust)]; pathlib.Path('windows-roots.pem').write_text(''.join(roots), encoding='ascii')"
$env:SSL_CERT_FILE = (Resolve-Path .\windows-roots.pem).Path
```
