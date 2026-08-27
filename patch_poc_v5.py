#!/usr/bin/env python3
import pathlib, shutil, datetime
p = pathlib.Path("poc.sh"); s = p.read_text()
shutil.copy(p, "poc.sh.bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
done = []
assert 'startswith("-")' in s, "surgery heredoc bukan v4 — cek SURGEOF"

lines = s.splitlines(keepends=True)
si = ei = -1
for i, ln in enumerate(lines):
    if si == -1 and ln.startswith("#") and "[2b/9] GENESIS CALIBRATION" in ln:
        si = i
    if ln.startswith("#") and "[3/9] discovery adaptif" in ln:
        ei = i
assert si != -1 and ei != -1 and si < ei, "anchor [2b]/[3/9] tidak ditemukan"

BLOCK = r'''# ---------------------------------------------------------------- [2b/9] GENESIS CALIBRATION v5
# v4: 'reth=?' = probe RUSAK (discv5 AddrInUse di UDP 39998 FIXED), bukan
# divergensi. v5: port p2p/disc DINAMIS ACAK + flag identik victim asli +
# cleanup sisa container + dump 'ss' saat gagal.
# INSIGHT: aktivasi plato reth-bsc BERBASIS BLOCK (is_plato_active_at_block
# di get_finalized_number_and_hash & pre_execution.rs); template sudah punya
# platoBlock:7 → plato TIDAK memengaruhi hash genesis. Divergensi all-zero
# (0x61ca) berasal dari shanghai/cancun/prague=0. Kandidat utama '-plato'
# = replika persis config run 07:08 yang dulu MATCH.
echo "[2b/9] Genesis calibration v5..."
docker rm -f reth-probe reth-victim >/dev/null 2>&1 || true  # sisa run lama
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

reth_probe() { # $1=file genesis -> echo hash; kosong = gagal (lihat probe-reth-crash.log)
  local gf="$1" pp p2p disc h i running
  docker rm -f reth-probe >/dev/null 2>&1
  pp=8599; while port_busy "$pp"; do pp=$((pp+1)); done
  p2p=$((20000 + RANDOM % 20000)); while port_busy "$p2p"; do p2p=$((20000 + RANDOM % 20000)); done
  disc=$((p2p + 1))
  rm -f "$OUT/probe-reth-crash.log"
  PROBE_PID=""
  if [ -n "$RETH_BIN" ]; then
    rm -rf "$WORKDIR/probe-reth-data"; mkdir -p "$WORKDIR/probe-reth-data"
    RUST_LOG=error nohup "$RETH_BIN" node --chain "$gf" --datadir "$WORKDIR/probe-reth-data" \
      --port "$p2p" --discovery.port "$disc" --nat none \
      --http --http.addr 127.0.0.1 --http.port "$pp" --http.api eth \
      >"$OUT/probe-reth.log" 2>&1 &
    PROBE_PID=$!
  else
    docker run -d --name reth-probe --network host \
      -v "$gf":/genesis.json:ro -e RUST_LOG=error \
      "$VICTIM_IMAGE" node --chain /genesis.json --datadir /probe-data \
      --port "$p2p" --discovery.port "$disc" --nat none \
      --http --http.addr 127.0.0.1 --http.port "$pp" --http.api eth \
      >"$OUT/probe-reth.log" 2>&1 || { echo ""; return 1; }
  fi
  h=""
  for i in $(seq 1 180); do
    h=$(rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["0x0",false],"id":1}' \
      "http://127.0.0.1:$pp" | jq -r '.result.hash // empty')
    [ -n "$h" ] && break
    if [ -n "$PROBE_PID" ]; then
      kill -0 "$PROBE_PID" 2>/dev/null || break
    else
      running=$(docker inspect -f '{{.State.Running}}' reth-probe 2>/dev/null)
      [ "$running" = "true" ] || break
    fi
    sleep 0.5
  done
  if [ -z "$h" ]; then
    { echo "=== probe reth GAGAL: $gf (rpc=$pp p2p=$p2p disc=$disc) ==="
      echo "--- docker ps -a:"; docker ps -a --format '{{.Names}}  {{.Status}}' 2>&1 | head -n 15
      echo "--- ss -lunp (UDP):"; ss -lunp 2>/dev/null | head -n 30
      echo "--- ss -ltnp (TCP port probe):"; ss -ltnp 2>/dev/null | grep -E ":($p2p|$pp)\b" || echo "(tidak ada)"
      echo "--- probe-reth.log:"; tail -n 20 "$OUT/probe-reth.log" 2>/dev/null
      echo "--- docker logs reth-probe:"; docker logs reth-probe 2>&1 | tail -n 40
      echo "--- state:"; docker inspect -f '{{.State.Status}} exit={{.State.ExitCode}} err={{.State.Error}}' reth-probe 2>&1
    } > "$OUT/probe-reth-crash.log" 2>&1
  fi
  [ -n "$PROBE_PID" ] && kill "$PROBE_PID" 2>/dev/null
  docker rm -f reth-probe >/dev/null 2>&1
  echo "$h"
}

CAL_LOG="$OUT/genesis-calibration.log"; : > "$CAL_LOG"

# SANITY (mode ""): semua Time=ft. Harus MATCH — reth=? berarti probe rusak.
SC="$WORKDIR/sanity.json"
cp "$DEPLOY_DIR/genesis/genesis.json" "$SC"
POC_SURGERY_MODE="" python3 "$DEPLOY_DIR/genesis_surgery.py" "$SC" >>"$CAL_LOG" 2>&1
SHG=$(geth_probe "$SC"); SHR=$(reth_probe "$SC"); rm -f "$SC"
printf '    %-18s geth=%s reth=%s\n' "SANITY:none" "${SHG:-?}" "${SHR:-?}" | tee -a "$CAL_LOG"
if [ -z "$SHR" ]; then
  echo "FATAL: probe reth tidak menjawab utk sanity — PROBE rusak, bukan divergensi."
  echo "  Kirim: $OUT/probe-reth-crash.log"; exit 1
fi
if [ "$SHG" != "$SHR" ]; then
  echo "FATAL: sanity diverge (geth=$SHG reth=$SHR) — kirim $CAL_LOG"; exit 1
fi
echo "    sanity OK — probe sehat (baseline: $SHG)"

# Kandidat: '-plato' duluan (replika 07:08 — diprediksi MATCH, plato aktif via platoBlock:7)
WINNER=""
for CAND in "-plato" "plato" "plato,ramanujan"; do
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

# ---------------------------------------------------------------- [2c/9] CLUSTER ENSURE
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
lines[si:ei] = [BLOCK]
s = "".join(lines)
done.append("[-] [2b]/[2c] v4 -> v5 (probe dinamis + kandidat -plato duluan)")

if 'export POC_SURGERY_MODE="plato"' in s:
    s = s.replace('export POC_SURGERY_MODE="plato"', 'export POC_SURGERY_MODE="-plato"')
    done.append("[+] [2/9] fresh-reset default -> -plato")
if "printf 'plato %s\\n' \"$(m_blk0)\"" in s:
    s = s.replace("printf 'plato %s\\n' \"$(m_blk0)\"",
                  "printf '%s %s\\n' \"-plato\" \"$(m_blk0)\"")
    done.append("[+] marker fresh-reset -> '-plato <hash>'")

p.write_text(s)
print("\n".join(done))
