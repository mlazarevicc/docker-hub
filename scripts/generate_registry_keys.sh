#!/bin/sh
set -eu
umask 077

if [ "$#" -ne 1 ]; then
    echo "Usage: sh scripts/generate_registry_keys.sh NEW_DIRECTORY" >&2
    exit 1
fi

mkdir -- "$1"
openssl req -x509 -newkey rsa:3072 -nodes -days 365 -sha256 \
    -subj /CN=django-registry-token-signer \
    -keyout "$1/signing-key.pem" -out "$1/signing-cert.pem"
