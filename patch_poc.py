#!/usr/bin/env python3
import pathlib, shutil, datetime

p = pathlib.Path("poc.sh"); s = p.read_text()
shutil.copy(p, "poc.sh.bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
done = []

UNIFY = r'''# ---------------------------------------------------------------- [2b/9] UNIFY-GENESIS
# One-shot safety net: apapun state kotor sebelumnya (chaindata lama, genesis
# beda versi), fase ini KONVERGEN: stop cluster -> patch template genesis ->
# 'geth init' ulang SEMUA validator dari template yang sama -> restart via
# replay cmdline -> pin GENESIS_JSON utk victim. Idempotent (~1-2 menit/run).
echo "[2b/9] UNIFY-GENESIS: satu genesis kanonik utk validator & victim..."
UG_LOG="$OUT/genesis-unify.log"; : > "$UG_LOG"

ug_rpc_up() {
  curl -s -m 2 -X POST -H 'Content-Type: application/json' \
    --data '{"jsonrpc":"2.0","method":"eth_blockNumber","params":[],"id":1}' \
    "http://127.0.0.1:$1" 2>/dev/null | grep -q '"result"'
}
ug_wait_rpc() { # $1=port $2=max_iter
  for _ in $(seq 1 "${2:-60}"); do ug_rpc_up "$1" && return 0; sleep 2; done
  return 1
}

if ! ug_wait_rpc 8545 30; then
  echo "FATAL: validator(8545) tidak merespon RPC — lihat $OUT/deploy-reset.log"
  exit 1
fi

# (1) tangkap cmdline + cwd proses geth validator (untuk replay restart)
UG_REPLAY="$WORKDIR/validator-cmds.txt"; : > "$UG_REPLAY"
ps -eo pid=,args= 2>/dev/null | grep -F geth | grep -F '.local/node' | grep -v grep \
  | while read -r pid rest; do
      cwd=$(readlink "/proc/$pid/cwd" 2>/dev/null || echo "$DEPLOY_DIR")
      printf '%s\t%s\n' "$cwd" "$rest" >> "$UG_REPLAY"
    done
echo "    proses validator utk replay: $(wc -l < "$UG_REPLAY")"

# (2) stop total
( cd "$DEPLOY_DIR" && bash ./bsc_cluster.sh stop ) >>"$UG_LOG" 2>&1 || true
pkill -f 'node-deploy/.local/node' 2>/dev/null || true
sleep 3

# (3) patch template: all-zero + PAKSA platoTime=0 (jq menambah key bila absen)
if [ ! -f "$DEPLOY_DIR/genesis_surgery.py" ]; then
  cat > "$DEPLOY_DIR/genesis_surgery.py" <<'SURG2'
import json,sys
p=sys.argv[1]; g=json.load(open(p)); c=g.setdefault("config",{})
for k in list(c.keys()):
    if k.endswith("Time"): c[k]=0
c.setdefault("platoTime",0)
json.dump(g,open(p,"w"),indent=2)
SURG2
fi
python3 "$DEPLOY_DIR/genesis_surgery.py" "$DEPLOY_DIR/genesis/genesis.json" >>"$UG_LOG" 2>&1 \
  || { echo "FATAL: genesis_surgery gagal — lihat $UG_LOG"; exit 1; }
jq '.config.platoTime = 0' "$DEPLOY_DIR/genesis/genesis.json" > "$DEPLOY_DIR/genesis/.g.tmp" \
  && mv "$DEPLOY_DIR/genesis/.g.tmp" "$DEPLOY_DIR/genesis/genesis.json" \
  || { echo "FATAL: jq platoTime gagal"; exit 1; }

# (4) binary geth (bin/ build node-deploy > find dalam deploy > PATH)
UG_GETH="$DEPLOY_DIR/bin/geth"
[ -x "$UG_GETH" ] || UG_GETH="$(find "$DEPLOY_DIR" -maxdepth 4 -type f -name geth -perm -u+x 2>/dev/null | head -n1)"
[ -n "${UG_GETH:-}" ] && [ -x "$UG_GETH" ] || UG_GETH="$(command -v geth || true)"
[ -n "${UG_GETH:-}" ] && [ -x "$UG_GETH" ] || { echo "FATAL: binary geth tidak ditemukan"; exit 1; }
echo "    geth: $UG_GETH"

# (5) re-init semua node (nodekey dipertahankan -> enode & StaticNodes tetap valid)
UG_NODES=0
for nd in "$DEPLOY_DIR"/.local/node*/; do
  nd="${nd%/}"; [ -d "$nd" ] || continue
  UG_NODES=$((UG_NODES+1))
  [ -f "$nd/geth/nodekey" ] && cp "$nd/geth/nodekey" "$nd/nodekey.bak"
  rm -rf "$nd/geth"
  cp "$DEPLOY_DIR/genesis/genesis.json" "$nd/genesis.json"
  "$UG_GETH" init --datadir "$nd" "$nd/genesis.json" >>"$UG_LOG" 2>&1 \
    || { echo "FATAL: geth init gagal utk $nd — lihat $UG_LOG"; exit 1; }
  [ -f "$nd/nodekey.bak" ] && { mkdir -p "$nd/geth"; mv -f "$nd/nodekey.bak" "$nd/geth/nodekey"; }
done
[ "$UG_NODES" -ge 1 ] || { echo "FATAL: tidak ada .local/node*"; exit 1; }
echo "    re-init OK: $UG_NODES node | platoTime=$(jq -r '.config.platoTime' "$DEPLOY_DIR/genesis/genesis.json")"

# (6) restart (replay cmdline persis; fallback subcommand start)
if [ -s "$UG_REPLAY" ]; then
  while IFS=$'\t' read -r ugcwd ugcmd; do
    [ -n "$ugcmd" ] || continue
    ( cd "$ugcwd" 2>/dev/null || cd "$DEPLOY_DIR"; nohup bash -c "$ugcmd" >>"$UG_LOG" 2>&1 & )
  done < "$UG_REPLAY"
  echo "    validator direstart (replay cmdline)"
else
  ( cd "$DEPLOY_DIR" && bash ./bsc_cluster.sh start ) >>"$UG_LOG" 2>&1 || true
  echo "    validator direstart (bsc_cluster.sh start)"
fi

# (7) health check + hash gate
if ! ug_wait_rpc 8545 60; then
  echo "FATAL: cluster tidak bangkit pasca re-init — kirim $UG_LOG"
  tail -15 "$UG_LOG"; exit 1
fi
UG_HEAD=-1
for _ in $(seq 1 60); do
  UG_HEAD=$(jnum "http://127.0.0.1:8545" latest)
  [ "$UG_HEAD" -ge 1 ] 2>/dev/null && break
  sleep 2
done
UG_HASH=$(rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["0x0",false],"id":1}' \
  "http://127.0.0.1:8545" | jq -r '.result.hash // "null"')
UG_PEERS=$(rpc_raw '{"jsonrpc":"2.0","method":"net_peerCount","params":[],"id":1}' \
  "http://127.0.0.1:8545" | jq -r '.result // "0x0"' 2>/dev/null)
echo "    cluster hidup: head=$UG_HEAD genesis=$UG_HASH peers=$UG_PEERS"
[ "$UG_PEERS" = "0x0" ] && echo "    WARN: peers=0 — validator belum saling connect; cek $UG_LOG"

# (8) PIN genesis kanonik utk victim — find-by-mtime dinonaktifkan
GENESIS_JSON="$DEPLOY_DIR/genesis/genesis.json"
echo "    genesis kanonik utk victim: $GENESIS_JSON"
'''

ANCHOR = "# ---------------------------------------------------------------- [3/9] discovery adaptif"
if "UNIFY-GENESIS" not in s:
    assert ANCHOR in s, "anchor [3/9] tidak ditemukan — struktur poc.sh beda, kirim file ke maintainer"
    s = s.replace(ANCHOR, UNIFY + "\n" + ANCHOR, 1)
    done.append("[+] fase [2b/9] UNIFY-GENESIS di-inject (self-healing genesis)")

old_fix = 'echo "  Fix: ./poc.sh clean && pkill -af \'node-deploy/.local/node\'; CLUSTER_RESET=1 ./poc.sh"'
new_fix = 'echo "  Divergensi geth-vs-reth atas file genesis yang SAMA. Kirim utk analisis:"\n  echo "    jq -c \'.config\' poc-attack/node-deploy/genesis/genesis.json  +  kedua hash di atas"'
if old_fix in s:
    s = s.replace(old_fix, new_fix)
    done.append("[+] pesan FATAL mismatch di-update (kasus divergensi geth-vs-reth)")

dup = 'fmt.Println("ENODE:", enode)\n    fmt.Println("ENODE:", enode)'
if dup in s:
    s = s.replace(dup, 'fmt.Println("ENODE:", enode)')
    done.append("[+] duplikat print ENODE dihapus")

p.write_text(s)
print("\n".join(done) if done else "sudah terpatch (idempotent)")
