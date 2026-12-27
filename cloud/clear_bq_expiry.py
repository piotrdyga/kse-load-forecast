"""One-off: switch off the 60-day expiry left over from the BigQuery sandbox.

The datasets were created before billing was linked, so they have a default table expiry of
60 days and every table and view has its own expiry date. With billing linked both can be
removed, so nothing disappears any more. Run once:  python cloud/clear_bq_expiry.py
"""

from google.cloud import bigquery

PROJECT = "kse-load-forecast"
DATASETS = ["kse_raw", "kse_staging", "kse_intermediate", "kse_marts"]

client = bigquery.Client(project=PROJECT, location="EU")
for name in DATASETS:
    dataset = client.get_dataset(f"{PROJECT}.{name}")
    dataset.default_table_expiration_ms = None
    client.update_dataset(dataset, ["default_table_expiration_ms"])
    for item in client.list_tables(dataset):
        table = client.get_table(item.reference)
        table.expires = None
        client.update_table(table, ["expires"])
        print(f"{name}.{table.table_id}: no expiry")
