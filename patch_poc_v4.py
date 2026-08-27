#!/usr/bin/env python3
import pathlib, shutil, datetime
p = pathlib.Path("poc.sh"); s = p.read_text()
shutil.copy(p, "poc.sh.bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
done = []

# (1) surgery v4: mode "-key" = HAPUS key (-> aktivasi block-based)
SURG_V4 = r'''import json, os, sys, time
p = sys.argv[1]
mode = os.environ.get("POC_SURGERY_MODE", "plato")
g = json.load(open(p)); c = g.setdefault("config", {})
t = g.get("timestamp", 0)
try:
    ts = int(t, 0) if isinstance(t, str) else int(t)
except Exception:
    ts = 0
ft = ts + 3600 if ts > 0 else int(time.time()) + 3600
for k in list(c.keys()):
    if k.endswith("Time"):
        c[k] = ft
for f in [x.strip() for x in mode.split(",") if x.strip()]:
    if f.startswith("-"):
        c.pop(f[1:] + "Time", None)
    else:
        c[f + "Time"] = 0
json.dump(g, open(p, "w"), indent=2)
print("[surgery v4] mode=%r ft=%d" % (mode, ft))
'''
a = s.find("<<'SURGEOF'"); assert a != -1, "SURGEOF tidak ditemukan"
b = s.find("\nSURGEOF\n", a); assert b != -1
s = s[:a] + "<<'SURGEOF'\n" + SURG_V4 + "SURGEOF\n" + s[b + len("\nSURGEOF\n"):]
done.append("[+] surgery v4 (mode '-key' = hapus Time key)")

# (2) fresh-reset default -> plato (kandidat terkuat)
s = s.replace('export POC_SURGERY_MODE="plato,ramanujan"', 'export POC_SURGERY_MODE="plato"')
s = s.replace("printf 'plato,ramanujan %s\\n' \"$(m_blk0)\"", "printf 'plato %s\\n' \"$(m_blk0)\"")

# (3) ganti [2b]+[2c] -> v4
BLOCK = r'''# ---------------------------------------------------------------- [2b/9] GENESIS CALIBRATION v4
# Empirik: hash genesis GETH invariant thd config; hash RETH berubah bila fork
# penambah field header (shanghai/cancun/prague) aktif di genesis. Plato TIDAK
# menambah field header. v3 rusak: 'reth=?' = probe tak menjawab (bukan beda
# hash). v4: datadir internal (tanpa mount host), deteksi mati dini, dump docker
# logs saat gagal, dan SANITY (mode "" = replika config run 07:08 yang match).
echo "[2b/9] Genesis calibration v4..."
UG_GETH="$DEPLOY_DIR/bin/geth"
[ -x "$UG_GETH" ] || UG_GETH="$(find "$DEPLOY_DIR" -maxdepth 4 -type f -name geth -perm -u+x 2>/dev/null | head -n1)"
{ [ -n "${UG_GETH:-}" ] && [ -x "$UG_GETH" ]; } || UG_GETH="$(command -v geth || true)"
[ -n "${UG_GETH:-}" ] && [ -x "$UG_GETH" ] || { echo "FATAL: binary geth tidak ditemukan"; exit 1; }
echo "    geth: $UG_GETH"

if [ -z "$RETH_BIN" ] && ! docker image inspect "$VICTIM_IMAGE" >/dev/null 2>&1; then
  echo "    build image reth (sekali; log: $OUT/victim-build.log)..."
  if ! grep -q "^poc-attack" "$RETH_SRC/.dockerignore" 2>/dev/null; then
    printf '\n# --- poc.sh ---\npoc-attack\ntarget\n.git\ndist\ndiag\n' >> "$RETH_SRC/.dockerignore"
  fi
  docker build -t "$VICTIM_IMAGE" --build-arg BUILD_PROFILE=release \
    --build-arg FEATURES="${RETH_FEATURES:-jemalloc,asm-keccak}" \
    "$RETH_SRC" >"$OUT/victim-build.log" 2>&1 \
    || { echo "FATAL: build docker reth gagal — lihat $OUT/victim-build.log"; exit 1; }
fi
if [ -z "$RETH_BIN" ]; then
  docker run --rm "$VICTIM_IMAGE" --version >"$OUT/probe-reth.log" 2>&1 \
    || { echo "FATAL: image reth tak jalan (--version gagal) — $OUT/probe-reth.log"; exit 1; }
fi

m_rpc_up() { curl -s -m 2 -X POST -H 'Content-Type: application/json' \
  --data '{"jsonrpc":"2.0","method":"eth_blockNumber","params":[],"id":1}' \
  http://127.0.0.1:8545 2>/dev/null | grep -q '"result"'; }
m_blk0() { rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["0x0",false],"id":1}' \
  http://127.0.0.1:8545 | jq -r '.result.hash // empty'; }

geth_probe() { # $1=file genesis -> echo hash
  local gd; gd="$WORKDIR/probe-geth-data"; rm -rf "$gd"; mkdir -p "$gd"
  "$UG_GETH" init --datadir "$gd" "$1" 2>&1 \
    | grep -oP 'Successfully wrote genesis state\s+hash=\K0x[0-9a-f]+' | head -n1
  rm -rf "$gd"
}

reth_probe() { # $1=file genesis -> echo hash (kosong = gagal; lihat probe-reth-crash.log)
  local gf="$1" pp h i running
  pp=8599; while port_busy "$pp"; do pp=$((pp+1)); done
  docker rm -f reth-probe >/dev/null 2>&1
  rm -f "$OUT/probe-reth-crash.log"
  if [ -n "$RETH_BIN" ]; then
    rm -rf "$WORKDIR/probe-reth-data"; mkdir -p "$WORKDIR/probe-reth-data"
    RUST_LOG=error nohup "$RETH_BIN" node --chain "$gf" --datadir "$WORKDIR/probe-reth-data" \
      --port 39999 --discovery.port 39998 --nat none \
      --http --http.addr 127.0.0.1 --http.port "$pp" --http.api eth \
      >"$OUT/probe-reth.log" 2>&1 &
    PROBE_PID=$!
  else
    docker run -d --name reth-probe --network host \
      -v "$gf":/genesis.json:ro -e RUST_LOG=error \
      "$VICTIM_IMAGE" node --chain /genesis.json --datadir /probe-data \
      --port 39999 --discovery.port 39998 --nat none \
      --http --http.addr 127.0.0.1 --http.port "$pp" --http.api eth \
      >"$OUT/probe-reth.log" 2>&1 || { echo ""; return 1; }
    PROBE_PID=""
  fi
  h=""
  for i in $(seq 1 45); do
    h=$(rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["0x0",false],"id":1}' \
      "http://127.0.0.1:$pp" | jq -r '.result.hash // empty')
    [ -n "$h" ] && break
    if [ -n "$PROBE_PID" ]; then
      kill -0 "$PROBE_PID" 2>/dev/null || break
    else
      running=$(docker inspect -f '{{.State.Running}}' reth-probe 2>/dev/null)
      [ "$running" = "true" ] || break
    fi
    sleep 1
  done
  if [ -z "$h" ]; then
    { echo "=== probe reth GAGAL: $gf (rpc port $pp) ==="
      echo "--- probe-reth.log:"; tail -20 "$OUT/probe-reth.log" 2>/dev/null
      echo "--- docker logs reth-probe:"; docker logs reth-probe 2>&1 | tail -40
      echo "--- state:"; docker inspect -f '{{.State.Status}} exit={{.State.ExitCode}} err={{.State.Error}}' reth-probe 2>&1
    } > "$OUT/probe-reth-crash.log" 2>&1
  fi
  if [ -n "$PROBE_PID" ]; then kill "$PROBE_PID" 2>/dev/null; fi
  docker rm -f reth-probe >/dev/null 2>&1
  echo "$h"
}

CAL_LOG="$OUT/genesis-calibration.log"; : > "$CAL_LOG"

# SANITY: mode "" (semua Time=ft, tanpa perubahan lain) = replika config run
# 07:08 yang dulu MATCH. Gagal di sini = PROBE rusak, bukan divergensi.
SC="$WORKDIR/sanity.json"
cp "$DEPLOY_DIR/genesis/genesis.json" "$SC"
POC_SURGERY_MODE="" python3 "$DEPLOY_DIR/genesis_surgery.py" "$SC" >>"$CAL_LOG" 2>&1
SHG=$(geth_probe "$SC"); SHR=$(reth_probe "$SC"); rm -f "$SC"
printf '    %-18s geth=%s reth=%s\n' "SANITY:none" "${SHG:-?}" "${SHR:-?}" | tee -a "$CAL_LOG"
if [ -z "$SHR" ]; then
  echo "FATAL: probe reth tidak menjawab bahkan utk sanity — PROBE rusak, bukan divergensi."
  echo "  Kirim: $OUT/probe-reth-crash.log"
  exit 1
fi
if [ "$SHG" != "$SHR" ]; then
  echo "FATAL: sanity diverge (geth=$SHG reth=$SHR) — kondisi baru; kirim $CAL_LOG"
  exit 1
fi
echo "    sanity OK — probe sehat (baseline: $SHG)"

WINNER=""
for CAND in "plato" "-plato" "plato,ramanujan"; do
  CP="$WORKDIR/cand.json"
  cp "$DEPLOY_DIR/genesis/genesis.json" "$CP"
  POC_SURGERY_MODE="$CAND" python3 "$DEPLOY_DIR/genesis_surgery.py" "$CP" >>"$CAL_LOG" 2>&1 \
    || { rm -f "$CP"; printf '    %-18s surgery GAGAL\n' "$CAND" | tee -a "$CAL_LOG"; continue; }
  HG=$(geth_probe "$CP"); HR=$(reth_probe "$CP"); rm -f "$CP"
  VERD="diverge"; { [ -n "$HG" ] && [ "$HG" = "$HR" ]; } && VERD="MATCH"
  printf '    %-18s geth=%s reth=%s  %s\n' "$CAND" "${HG:-?}" "${HR:-?}" "$VERD" | tee -a "$CAL_LOG"
  [ "$VERD" = "MATCH" ] && { WINNER="$CAND"; break; }
done
[ -n "$WINNER" ] || { echo "FATAL: tidak ada kandidat match — kirim $CAL_LOG + probe-reth-crash.log"; exit 1; }
echo "    WINNER: $WINNER"

# ---------------------------------------------------------------- [2c/9] CLUSTER ENSURE v4
echo "[2c/9] Cluster ensure (winner=$WINNER)..."
MARK="$DEPLOY_DIR/.cluster-ok"
if [[ "$WINNER" == -* ]]; then EXPECT_PT="null"; else EXPECT_PT="0"; fi
NEED=0
[ -n "${CLUSTER_RESET:-}" ] && NEED=1
m_rpc_up || NEED=1
if [ -f "$MARK" ]; then
  read -r MW MH < "$MARK" 2>/dev/null || MW=""
  [ "$MW" = "$WINNER" ] || NEED=1
  if m_rpc_up && [ -n "${MH:-}" ]; then [ "$(m_blk0)" != "$MH" ] && NEED=1; fi
else
  NEED=1
fi
if [ "$NEED" = "1" ]; then
  echo "    reset cluster (surgery mode=$WINNER)..."
  pkill -f 'node-deploy/.local/node' 2>/dev/null || true
  pkill -f 'node-deploy/bin/geth' 2>/dev/null || true
  sleep 2
  POC_SURGERY_MODE="$WINNER" python3 "$DEPLOY_DIR/genesis_surgery.py" \
    "$DEPLOY_DIR/genesis/genesis.json" >/dev/null 2>&1 || true
  export POC_SURGERY_MODE="$WINNER"
  ( cd "$DEPLOY_DIR" && bash ./bsc_cluster.sh reset ) >"$OUT/deploy-reset.log" 2>&1 \
    || { echo "FATAL: reset gagal — tail:"; tail -30 "$OUT/deploy-reset.log"; exit 1; }
  UGOK=0
  for i in $(seq 1 120); do m_rpc_up && { UGOK=1; break; }; sleep 2; done
  [ "$UGOK" = "1" ] || { echo "FATAL: cluster tidak bangkit — kirim $OUT/deploy-reset.log"; exit 1; }
  MH=$(m_blk0)
  PT=$(jq -r '.config.platoTime // "null"' "$DEPLOY_DIR/genesis/genesis.json")
  HG2=$(geth_probe "$DEPLOY_DIR/genesis/genesis.json")
  if [ "$PT" != "$EXPECT_PT" ] || [ "$HG2" != "$MH" ]; then
    echo "FATAL: surgery tak konsisten dgn chain (platoTime=$PT expect=$EXPECT_PT tpl=$HG2 chain=$MH)."
    echo "  Kirim: grep -n 'patch_genesis_for_reth\|prepare_config\|init' $DEPLOY_DIR/bsc_cluster.sh | head -30"
    exit 1
  fi
  printf '%s %s\n' "$WINNER" "$MH" > "$MARK"
  echo "    cluster OK: genesis=$MH platoTime=$PT (winner=$WINNER)"
else
  echo "    cluster sesuai (marker: $(cat "$MARK")) — skip reset"
fi
GENESIS_JSON="$DEPLOY_DIR/genesis/genesis.json"
echo "    PIN victim genesis: $GENESIS_JSON"

'''
START = "# ---------------------------------------------------------------- [2b/9] GENESIS CALIBRATION"
ANCHOR = "# ---------------------------------------------------------------- [3/9] discovery adaptif"
a = s.find(START); assert a != -1, "blok [2b] lama tidak ditemukan"
b = s.find(ANCHOR, a); assert b != -1
s = s[:a] + BLOCK + s[b:]
done.append("[-] [2b]/[2c] v3 -> v4 (probe fix + sanity + kandidat -plato)")

p.write_text(s)
print("\n".join(done))
