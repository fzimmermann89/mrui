#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
project=$(gcloud config get-value project)
account="mrui-demo@${project:?Set a project with gcloud config set project PROJECT_ID}.iam.gserviceaccount.com"

case "${1:-}" in
  --setup)
    tmp=$(mktemp -d)
    trap 'rm -f "$tmp/users.json"; rmdir "$tmp"' EXIT
    export MRUI_USERS_FILE="$tmp/users.json"
    uv run --python 3.14 --no-project --with pydantic-settings python -m mrui.users add demo

    gcloud services enable run.googleapis.com secretmanager.googleapis.com iam.googleapis.com
    gcloud iam service-accounts create mrui-demo
    gcloud secrets create mrui-users --data-file="$MRUI_USERS_FILE"
    gcloud secrets add-iam-policy-binding mrui-users \
      --member="serviceAccount:$account" --role=roles/secretmanager.secretAccessor
    exit 0
    ;;
  --gpu) gpu=(--gpu=1 --gpu-type=nvidia-l4 --no-gpu-zonal-redundancy --max-instances=1) ;;
  '') gpu=(--gpu=0) ;;
  *) echo "Usage: $0 [--setup | --gpu]" >&2; exit 2 ;;
esac

# Cloud Run terminates HTTPS. MRui handles sign-in and writes sessions to a local copy.
gcloud run deploy mrui-demo \
  --region=europe-west4 --service-account="$account" --no-invoker-iam-check \
  --image="${MRUI_IMAGE:-ghcr.io/fzimmermann89/mrui:latest}" --port=8000 \
  --execution-environment=gen2 --min=0 --max=1 --cpu=4 --memory=16Gi --no-cpu-throttling "${gpu[@]}" \
  --set-secrets=/secrets/users.json=mrui-users:latest \
  --set-env-vars='MRUI_USERS_FILE=/data/config/users.json,MRUI_API_WORKERS=1,FORWARDED_ALLOW_IPS=*' \
  --command=/bin/sh --args='-c,cp /secrets/users.json "$MRUI_USERS_FILE" && exec prod'
