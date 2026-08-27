#!/usr/bin/env python3
import pathlib, shutil, datetime
p = pathlib.Path("poc.sh"); s = p.read_text()
shutil.copy(p, "poc.sh.bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
done = []

# ---------- (1) surgery -> v3 (mode via env; ft=ts+3600 deterministik) ----------
SURG_V3 = r'''import json, os, sys, time
p = sys.argv[1]
mode = os.environ.get("POC_SURGERY_MODE", "plato,ramanujan")
g = json.load(open(p)); c = g.setdefault("config", {})
try:
    ts = int(g.get("timestamp", 0))
except Exception:
    ts = 0
ft = ts + 3600 if ts > 0 else int(time.time()) + 3600
for k in list(c.keys()):
    if k.endswith("Time"):
        c[k] = ft
for f in [x.strip() for x in mode.split(",") if x.strip()]:
    c[f + "Time"] = 0
json.dump(g, open(p, "w"), indent=2)
print("[surgery v3] mode=%s ft=%d" % (mode, ft))
'''
if "<<'SURGEOF'" in s:
    a = s.index("<<'SURGEOF'")
    b = s.index("\nSURGEOF\n", a) + len("\nSURGEOF\n")
    s = s[:a] + "<<'SURGEOF'\n" + SURG_V3 + "SURGEOF\n" + s[b:]
    done.append("[+] surgery v3 (POC_SURGERY_MODE; ft=genesis_ts+3600)")

# ---------- (2) ganti blok reset [2/9] ----------
OLD = 'if [ -z "${CLUSTER_RESET:-}" ] && pgrep'
if OLD in s:
    a = s.find(OLD); b = s.find("\nfi\n", a) + len("\nfi\n")
    RESET_NEW = r'''# helper RPC cluster (dipakai [2/9] & [2c/9])
m_rpc_up() { curl -s -m 2 -X POST -H 'Content-Type: application/json' \
  --data '{"jsonrpc":"2.0","method":"eth_blockNumber","params":[],"id":1}' \
  http://127.0.0.1:8545 2>/dev/null | grep -q '"result"'; }
m_blk0() { rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["0x0",false],"id":1}' \
  http://127.0.0.1:8545 | jq -r '.result.hash // empty'; }

if [ ! -f "$DEPLOY_DIR/genesis/genesis.json" ]; then
  echo "    genesis template belum ada — reset awal (15-40 menit pertama kali)..."
  export POC_SURGERY_MODE="plato,ramanujan"
  ( cd "$DEPLOY_DIR" && bash ./bsc_cluster.sh reset ) >"$OUT/deploy-reset.log" 2>&1 \
    || { echo "FATAL: bsc_cluster.sh reset gagal — tail log:"; tail -30 "$OUT/deploy-reset.log"; exit 1; }
  for i in $(seq 1 90); do m_rpc_up && break; sleep 2; done
  m_rpc_up && printf 'plato,ramanujan %s\n' "$(m_blk0)" > "$DEPLOY_DIR/.cluster-ok"
else
  echo "    genesis template ada — kalibrasi hash dulu ([2b/9]); reset hanya bila perlu ([2c/9])"
fi
'''
    s = s[:a] + RESET_NEW + s[b:]
    done.append("[+] reset [2/9] -> hanya utk mesin segar")
elif "m_rpc_up() {" in s:
    done.append("[=] reset-block v3 sudah ada")
else:
    raise SystemExit("anchor reset if/else tidak ditemukan")

# ---------- (3) hapus [2b] v2 lama, injek [2b] CALIBRATION + [2c] ENSURE ----------
BLOCK = r'''# ---------------------------------------------------------------- [2b/9] GENESIS CALIBRATION
# Empirik: hash genesis GETH invariant thd config fork; hash RETH berubah bila
# fork tertentu aktif di genesis -> all-zero = divergensi permanen geth-vs-reth.
# Solusi: probe kandidat config MURAH (geth init + reth throwaway) sampai ketemu
# yang disetujui keduanya. Cluster TIDAK disentuh di fase ini.
# Kandidat: "plato,ramanujan" lalu "plato"; fork lain ft=ts+3600 (tak aktif selama run).
echo "[2b/9] Genesis calibration (probe geth vs reth — cluster tak disentuh)..."
UG_GETH="$DEPLOY_DIR/bin/geth"
[ -x "$UG_GETH" ] || UG_GETH="$(find "$DEPLOY_DIR" -maxdepth 4 -type f -name geth -perm -u+x 2>/dev/null | head -n1)"
{ [ -n "${UG_GETH:-}" ] && [ -x "$UG_GETH" ]; } || UG_GETH="$(command -v geth || true)"
[ -n "${UG_GETH:-}" ] && [ -x "$UG_GETH" ] || { echo "FATAL: binary geth tidak ditemukan"; exit 1; }
echo "    geth: $UG_GETH"

if [ -z "$RETH_BIN" ] && ! docker image inspect "$VICTIM_IMAGE" >/dev/null 2>&1; then
  echo "    build image reth utk probe (sekali; [4/9] reuse cache; log: $OUT/victim-build.log)..."
  if ! grep -q "^poc-attack" "$RETH_SRC/.dockerignore" 2>/dev/null; then
    printf '\n# --- poc.sh: keep build context small ---\npoc-attack\ntarget\n.git\ndist\ndiag\n' >> "$RETH_SRC/.dockerignore"
  fi
  docker build -t "$VICTIM_IMAGE" --build-arg BUILD_PROFILE=release \
    --build-arg FEATURES="${RETH_FEATURES:-jemalloc,asm-keccak}" \
    "$RETH_SRC" >"$OUT/victim-build.log" 2>&1 \
    || { echo "FATAL: build docker reth gagal — lihat $OUT/victim-build.log"; exit 1; }
fi

reth_probe() { # $1=file genesis -> echo hash (atau kosong)
  local gf="$1" pp pd h i rpid=""
  pd="$WORKDIR/probe-reth-data"; rm -rf "$pd"; mkdir -p "$pd"
  pp=8599; while port_busy "$pp"; do pp=$((pp+1)); done
  docker rm -f reth-probe >/dev/null 2>&1
  if [ -n "$RETH_BIN" ]; then
    RUST_LOG=error nohup "$RETH_BIN" node --chain "$gf" --datadir "$pd" \
      --port 39999 --discovery.port 39998 --nat none \
      --http --http.addr 127.0.0.1 --http.port "$pp" --http.api eth >/dev/null 2>&1 &
    rpid=$!
  else
    docker run -d --name reth-probe --network host \
      -v "$gf":/genesis.json:ro -v "$pd":/data \
      -e RUST_LOG=error "$VICTIM_IMAGE" node --chain /genesis.json --datadir /data \
      --port 39999 --discovery.port 39998 --nat none \
      --http --http.addr 127.0.0.1 --http.port "$pp" --http.api eth >/dev/null 2>&1 \
      || { rm -rf "$pd"; return 1; }
  fi
  h=""
  for i in $(seq 1 60); do
    h=$(rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["0x0",false],"id":1}' \
      "http://127.0.0.1:$pp" | jq -r '.result.hash // empty')
    [ -n "$h" ] && break
    sleep 1
  done
  [ -n "$rpid" ] && kill "$rpid" 2>/dev/null
  sleep 1
  docker rm -f reth-probe >/dev/null 2>&1
  rm -rf "$pd"
  echo "$h"
}

geth_probe() { # $1=file genesis -> echo hash
  local gd; gd="$WORKDIR/probe-geth-data"; rm -rf "$gd"; mkdir -p "$gd"
  "$UG_GETH" init --datadir "$gd" "$1" 2>&1 \
    | grep -oP 'Successfully wrote genesis state\s+hash=\K0x[0-9a-f]+' | head -n1
  rm -rf "$gd"
}

CAL_LOG="$OUT/genesis-calibration.log"; : > "$CAL_LOG"
WINNER=""
for CAND in "plato,ramanujan" "plato"; do
  CP="$WORKDIR/cand.json"
  cp "$DEPLOY_DIR/genesis/genesis.json" "$CP"
  POC_SURGERY_MODE="$CAND" python3 "$DEPLOY_DIR/genesis_surgery.py" "$CP" >>"$CAL_LOG" 2>&1 \
    || { rm -f "$CP"; printf '    %-16s surgery GAGAL\n' "$CAND" | tee -a "$CAL_LOG"; continue; }
  HG=$(geth_probe "$CP"); HR=$(reth_probe "$CP"); rm -f "$CP"
  if [ -n "$HG" ] && [ "$HG" = "$HR" ]; then
    printf '    %-16s geth=%s reth=%s  MATCH\n' "$CAND" "$HG" "$HR" | tee -a "$CAL_LOG"
    WINNER="$CAND"; break
  fi
  printf '    %-16s geth=%s reth=%s  diverge\n' "$CAND" "${HG:-?}" "${HR:-?}" | tee -a "$CAL_LOG"
done
[ -n "$WINNER" ] || {
  echo "FATAL: tidak ada kandidat genesis yang hash-nya disetujui geth & reth."
  echo "  Kirim utk analisis: $CAL_LOG  +  jq -c '.config' $DEPLOY_DIR/genesis/genesis.json"
  exit 1
}
echo "    WINNER: $WINNER (aktif di genesis; fork lain ft=ts+3600 — tak aktif selama run)"

# ---------------------------------------------------------------- [2c/9] CLUSTER ENSURE
# Reset HANYA bila: marker hilang / winner berubah / cluster mati / hash chain
# berubah / CLUSTER_RESET=1. Tanpa kill/replay — restart ditangani reset sendiri.
echo "[2c/9] Cluster ensure (winner=$WINNER)..."
MARK="$DEPLOY_DIR/.cluster-ok"
NEED=0
[ -n "${CLUSTER_RESET:-}" ] && NEED=1
m_rpc_up || NEED=1
if [ -f "$MARK" ]; then
  read -r MW MH < "$MARK" 2>/dev/null || MW=""
  [ "$MW" = "$WINNER" ] || NEED=1
  if m_rpc_up && [ -n "${MH:-}" ]; then
    [ "$(m_blk0)" != "$MH" ] && NEED=1
  fi
else
  NEED=1
fi
if [ "$NEED" = "1" ]; then
  echo "    reset cluster dengan surgery mode=$WINNER..."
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
  [ "$UGOK" = "1" ] || { echo "FATAL: cluster tidak bangkit pasca reset — kirim $OUT/deploy-reset.log"; exit 1; }
  MH=$(m_blk0)
  PT=$(jq -r '.config.platoTime // "null"' "$DEPLOY_DIR/genesis/genesis.json")
  HG2=$(geth_probe "$DEPLOY_DIR/genesis/genesis.json")
  if [ "$PT" != "0" ] || [ "$HG2" != "$MH" ]; then
    echo "FATAL: surgery tidak konsisten dgn chain (platoTime=$PT geth_tpl=$HG2 chain=$MH)."
    echo "  Kirim: grep -n 'patch_genesis_for_reth\|prepare_config\|init' $DEPLOY_DIR/bsc_cluster.sh | head -30"
    exit 1
  fi
  printf '%s %s\n' "$WINNER" "$MH" > "$MARK"
  echo "    cluster OK: genesis=$MH platoTime=0"
else
  echo "    cluster sudah sesuai (marker: $(cat "$MARK")) — skip reset"
fi
GENESIS_JSON="$DEPLOY_DIR/genesis/genesis.json"
echo "    PIN victim genesis: $GENESIS_JSON"

'''
ANCHOR = "# ---------------------------------------------------------------- [3/9] discovery adaptif"
assert ANCHOR in s, "anchor [3/9] tidak ditemukan"
for hdr in ("[2b/9] UNIFY-GENESIS v2", "[2b/9] GENESIS CALIBRATION"):
    a = s.find("# ---------------------------------------------------------------- " + hdr)
    if a != -1:
        b = s.find(ANCHOR, a)
        assert b != -1
        s = s[:a] + s[b:]
        if hdr.endswith("v2"): done.append("[-] blok [2b] v2 (kill/replay) dihapus")
s = s.replace(ANCHOR, BLOCK + ANCHOR, 1)
done.append("[+] [2b/9] CALIBRATION + [2c/9] ENSURE di-inject")

s = s.replace("Berulang? kirim audit-out/genesis-unify.log",
              "Berulang? kirim audit-out/genesis-calibration.log + deploy-reset.log")
p.write_text(s)
print("\n".join(done))
