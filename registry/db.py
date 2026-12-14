import psycopg

DatabaseError = psycopg.Error


CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS ny_business_registrations (
    dos_id text PRIMARY KEY,
    entity_name text NOT NULL,
    filing_date date,
    county text,
    jurisdiction text,
    entity_type text,
    updated_at timestamptz NOT NULL DEFAULT now()
)
"""

UPSERT = """
INSERT INTO ny_business_registrations AS existing (
    dos_id, entity_name, filing_date, county, jurisdiction, entity_type
)
VALUES (%s, %s, %s, %s, %s, %s)
ON CONFLICT (dos_id) DO UPDATE SET
    entity_name = EXCLUDED.entity_name,
    filing_date = EXCLUDED.filing_date,
    county = EXCLUDED.county,
    jurisdiction = EXCLUDED.jurisdiction,
    entity_type = EXCLUDED.entity_type,
    updated_at = now()
WHERE (existing.entity_name, existing.filing_date, existing.county,
       existing.jurisdiction, existing.entity_type)
IS DISTINCT FROM
      (EXCLUDED.entity_name, EXCLUDED.filing_date, EXCLUDED.county,
       EXCLUDED.jurisdiction, EXCLUDED.entity_type)
"""


def initialize(dsn):
    with psycopg.connect(dsn, connect_timeout=10) as connection:
        connection.execute(CREATE_TABLE)


def write_page(dsn, records):
    # The connection commits the whole page or rolls it back on error.
    with psycopg.connect(dsn, connect_timeout=10) as connection:
        with connection.cursor() as cursor:
            cursor.executemany(UPSERT, records)
            return cursor.rowcount
