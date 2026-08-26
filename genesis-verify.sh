#!/bin/bash
set -uo pipefail
cd /workspaces/reth-bsc
D="$PWD/poc-attack/node-deploy"
G="$D/bin/geth"; [ -x "$G" ] || G="$D/.local/node0/geth0"
FT=$(grep -oE "passedHardforkTime [0-9]+" "$D/.local/node0/hardforkTime.txt" 2>/dev/null | awk '{print $2}')
[ -z "$FT" ] && FT=$(( $(date +%s) + 40 ))
V="$PWD/poc-attack/audit-out/genesis-v5.json"; mkdir -p poc-attack/audit-out

python3 - "$D/genesis/genesis.json" "$V" "$FT" <<'PY'
import json, sys
src, dst, ft = sys.argv[1], sys.argv[2], int(sys.argv[3])
g = json.load(open(src)); cfg = g.setdefault("config", {})
for k in list(cfg):
    if k.endswith("Time"):
        cfg[k] = ft + 10 if k == "pasteurTime" else ft
for k in ("excessBlobGas","blobGasUsed","baseFeePerGas","withdrawalsHash","parentBeaconRoot","requestsHash"):
    g.pop(k, None)
g["timestamp"] = "0x5e9da7ce"
json.dump(g, open(dst, "w"), indent=2)
print("[*] forkTime=%d (pasteur=%d)" % (ft, ft+10))
PY

echo "[*] GETH scratch init..."
rm -rf /tmp/gscratch
GOUT=$("$G" --datadir /tmp/gscratch init "$V" 2>&1)
GH=$(echo "$GOUT" | grep -oE "hash=0x[0-9a-f]{64}" | head -1 | cut -d= -f2)
[ -z "$GH" ] && { echo "geth init GAGAL:"; echo "$GOUT" | tail -8; exit 1; }
echo "    geth : $GH"

echo "[*] RETH scratch (docker)..."
docker rm -f genv reth-victim >/dev/null 2>&1
docker run -d --name genv --network host -v "$V":/genesis.json:ro reth-bsc-poc \
  node --chain /genesis.json --datadir /tmp/genv --port 31398 --discovery.port 31399 --nat none \
  --http --http.addr 127.0.0.1 --http.port 8798 --http.api eth >/dev/null 2>&1
RH=""
for i in $(seq 1 60); do
  RH=$(curl -s -m 2 -X POST -H 'Content-Type: application/json' \
    --data '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["0x0",false],"id":1}' \
    http://127.0.0.1:8798 2>/dev/null | jq -r '.result.hash // empty' 2>/dev/null)
  [ -n "$RH" ] && break; sleep 1
done
RLOG=$(docker logs genv 2>&1 | tail -15); docker rm -f genv >/dev/null 2>&1
echo "    reth : $RH"

if [ -n "$RH" ] && [ "$GH" = "$RH" ]; then
  echo ">>> KONVERGEN ($GH). Jalankan: CLUSTER_RESET=1 ./poc.sh"
else
  echo ">>> BELUM konvergen (geth=$GH reth=$RH). reth tail:"; echo "$RLOG"
fi
