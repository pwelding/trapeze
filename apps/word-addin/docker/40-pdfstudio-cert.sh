#!/bin/sh
# Create the HTTPS certificate for https://localhost:3443 on first start, or when it is
# within 30 days of expiry. Files go to /certs (bind-mounted to .addin-certs/ in the repo):
#   pdfstudio-local-ca.crt  root that install.ps1 adds to the Windows user's trusted roots
#   localhost-chain.crt     server certificate + root, served by nginx
#   localhost.key           server private key
# The root is name-constrained to localhost and 127.0.0.1, and its private key is deleted
# right after it signs the server certificate, so it can never vouch for any other site.
set -eu

DIR="${PDFSTUDIO_CERT_DIR:-/certs}"
DAYS=397
CA="$DIR/pdfstudio-local-ca.crt"
CHAIN="$DIR/localhost-chain.crt"
KEY="$DIR/localhost.key"

if [ -s "$CA" ] && [ -s "$CHAIN" ] && [ -s "$KEY" ] \
  && openssl x509 -checkend 2592000 -noout -in "$CHAIN" >/dev/null 2>&1; then
  echo "pdfstudio-cert: using existing certificate in $DIR"
  exit 0
fi

mkdir -p "$DIR"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
umask 077

openssl req -x509 -new -newkey rsa:2048 -nodes -sha256 -days "$DAYS" \
  -keyout "$work/ca.key" -out "$work/ca.crt" \
  -subj "/O=PDF Studio/CN=PDF Studio local add-in root" \
  -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
  -addext "keyUsage=critical,keyCertSign,cRLSign" \
  -addext "nameConstraints=critical,permitted;DNS:localhost,permitted;IP:127.0.0.1/255.255.255.255" \
  >/dev/null 2>&1

openssl req -new -newkey rsa:2048 -nodes -sha256 \
  -keyout "$work/leaf.key" -out "$work/leaf.csr" -subj "/CN=localhost" >/dev/null 2>&1

cat > "$work/leaf.ext" <<EXT
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:localhost,IP:127.0.0.1
EXT

openssl x509 -req -sha256 -days "$DAYS" -in "$work/leaf.csr" \
  -CA "$work/ca.crt" -CAkey "$work/ca.key" -CAcreateserial \
  -extfile "$work/leaf.ext" -out "$work/leaf.crt" >/dev/null 2>&1

cat "$work/leaf.crt" "$work/ca.crt" > "$work/chain.crt"
# Write the key first and the root last, so install.ps1 (which waits for the root) sees a complete set.
install -m 600 "$work/leaf.key" "$KEY"
install -m 644 "$work/chain.crt" "$CHAIN"
install -m 644 "$work/ca.crt" "$CA"
echo "pdfstudio-cert: created a new localhost certificate in $DIR (run install.ps1 to trust it)"
