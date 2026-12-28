#!/bin/bash
# Cloud set-up for slice 2b, one action at a time. Run from the lab folder:
#   LAB_PROJECT=<your project id> maker/cloud_setup_2b.sh <number>
#
# Nothing here runs by itself and nothing here deletes anything. Each action needs the owner's approval
# first (see README.md). The project is named in every command; the default project of gcloud is not
# changed and nobody is logged in again. No key or token is written or shown.
set -euo pipefail
P=${LAB_PROJECT:?set LAB_PROJECT to the id of your own Google Cloud project}
LOC=US
REGION=us-central1
SRC=bookclub
OUT=bookclub_factory
SA=lab-dataform-run
SA_EMAIL="$SA@$P.iam.gserviceaccount.com"
REPO=catalogue-mailing
NUMBER=$(gcloud projects describe "$P" --format="value(projectNumber)")
AGENT="service-$NUMBER@gcp-sa-dataform.iam.gserviceaccount.com"
BQ="bq --project_id=$P --location=$LOC"

case "${1:-}" in
1)  # Dataset for the made-up source tables, and the four empty tables with typed columns.
    $BQ query --use_legacy_sql=false < maker/bigquery_setup.sql
    $BQ query --use_legacy_sql=false < maker/bigquery_setup_2b.sql
    ;;
2)  # Load the four tables from demo/data/. The columns and types are those of the tables; nothing is guessed.
    # A load adds rows. A table that already holds rows is left alone, so that a second run cannot double them.
    for t in members addresses mail_opt_outs do_not_contact; do
        have=$($BQ query --use_legacy_sql=false --format=csv "SELECT COUNT(*) FROM \`$P.$SRC.$t\`" | tail -1)
        if [ "$have" != "0" ]; then
            echo "$t already holds $have rows; not loaded again"
        else
            $BQ load --source_format=CSV --skip_leading_rows=1 --replace=false "$P:$SRC.$t" "demo/data/$t.csv"
        fi
    done
    for t in members addresses mail_opt_outs do_not_contact; do
        $BQ query --use_legacy_sql=false --format=csv "SELECT '$t' AS table_name, COUNT(*) AS row_count FROM \`$P.$SRC.$t\`" | tail -1
    done
    ;;
3)  # Dataset for the converted output.
    $BQ mk --dataset --description "Converted output of the migration factory lab. Written by Dataform runs." "$P:$OUT"
    ;;
4)  # The service account the converted SQL runs as, with three permissions and no more.
    gcloud iam service-accounts create "$SA" --project "$P" \
        --display-name "Runs the lab's converted SQL through Dataform"
    sleep 30    # Google needs a moment before a new account can be given a permission (seen 2026-12-18)
    gcloud projects add-iam-policy-binding "$P" --member "serviceAccount:$SA_EMAIL" \
        --role roles/bigquery.jobUser --condition=None --format="value(etag)" >/dev/null
    $BQ query --use_legacy_sql=false \
        "GRANT \`roles/bigquery.dataViewer\` ON SCHEMA \`$P.$SRC\` TO 'serviceAccount:$SA_EMAIL'"
    $BQ query --use_legacy_sql=false \
        "GRANT \`roles/bigquery.dataEditor\` ON SCHEMA \`$P.$OUT\` TO 'serviceAccount:$SA_EMAIL'"
    ;;
5)  # Google requires this: Dataform's own Google-managed account may act as that one service account.
    # That Google-managed account exists only after Dataform was used once: do action 6 before this one.
    # The grant takes a minute or two to work; a run started sooner fails with "permission to generate tokens".
    for role in roles/iam.serviceAccountUser roles/iam.serviceAccountTokenCreator; do
        gcloud iam service-accounts add-iam-policy-binding "$SA_EMAIL" --project "$P" \
            --member "serviceAccount:$AGENT" --role "$role" --format="value(etag)" >/dev/null
    done
    ;;
6)  # The Dataform repository, with no Git link, running as the service account.
    curl -sS -X POST \
        -H "Authorization: Bearer $(gcloud auth print-access-token)" -H "x-goog-user-project: $P" \
        -H "Content-Type: application/json" \
        -d "{\"serviceAccount\": \"$SA_EMAIL\"}" \
        "https://dataform.googleapis.com/v1/projects/$P/locations/$REGION/repositories?repositoryId=$REPO"
    echo
    ;;
show)  # Read-only: what exists now.
    $BQ ls --format=pretty "$P:" || true
    gcloud iam service-accounts list --project "$P" --format="value(email)" | sed 's/@.*//'
    curl -sS -H "Authorization: Bearer $(gcloud auth print-access-token)" -H "x-goog-user-project: $P" \
        "https://dataform.googleapis.com/v1/projects/$P/locations/$REGION/repositories" | head -40
    ;;
*)  echo "usage: maker/cloud_setup_2b.sh 1|2|3|4|5|6|show   (each number is one approved action; see README.md)"; exit 2 ;;
esac
