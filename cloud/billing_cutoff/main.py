"""Cost safety switch: unlinks EVERY project from the billing account once the monthly budget is used.

Based on Google's guide "Disable billing usage with notifications"
(https://docs.cloud.google.com/billing/docs/how-to/disable-billing-with-notifications), extended
from one project to the whole billing account: the budget (50 PLN a month, cost before free
credits) covers all projects paid from this account, so a project created by someone else on the
same account is stopped too. The budget publishes its state to a Pub/Sub topic several times a
day; when the cost has reached the budget, this Cloud Run function removes the billing account
from every linked project. Everything in them stops, so nothing more can be charged. Billing is
restored by hand in the console.

Limits: Google reports costs with a delay (hours, sometimes a day), so this is a safety switch,
not an exact cap. Someone who controls the Google account itself could also delete this switch;
against that only the account's own protection helps (2-step verification).
"""

import base64
import json
import os

import functions_framework
from google.cloud import billing_v1

BILLING_ACCOUNT = os.environ["BILLING_ACCOUNT"]  # e.g. 0123AB-4567CD-89EF01


@functions_framework.cloud_event
def stop_billing(cloud_event) -> None:
    data = json.loads(base64.b64decode(cloud_event.data["message"]["data"]).decode())
    cost, budget = data["costAmount"], data["budgetAmount"]
    print(f"Budget {data.get('budgetDisplayName')}: cost {cost} of {budget} {data.get('currencyCode')}")
    if cost < budget:
        return

    client = billing_v1.CloudBillingClient()
    linked = client.list_project_billing_info(name=f"billingAccounts/{BILLING_ACCOUNT}")
    for info in linked:
        if not info.billing_enabled:
            continue
        # An empty billing account name = unlink the project from billing.
        empty = billing_v1.ProjectBillingInfo()
        client.update_project_billing_info(name=info.name, project_billing_info=empty)
        print(f"Billing DISABLED for {info.project_id}: cost {cost} >= budget {budget}")
