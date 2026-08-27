#!/usr/bin/env python3
import pathlib, shutil, datetime
p = pathlib.Path("poc.sh"); s = p.read_text()
shutil.copy(p, "poc.sh.bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
done = []

# (1) HAPUS blok [2c] lama (guard v1 bentrok dengan headernya)
lines = s.splitlines(keepends=True); res = []; inside = False; n = 0
for ln in lines:
    if "[2c/9] UNIFY-GENESIS" in ln:
        inside = True; n += 1; continue
    if inside:
        if ln.startswith('echo "[3/9] Discovery'):
            inside = False; res.append(ln)
        else:
            n += 1
        continue
    res.append(ln)
s = "".join(res)
if n: done.append(f"[-] blok [2c] lama dihapus ({n} baris)")

BLOCK = r'''# ---------------------------------------------------------------- [2b/9] UNIFY-GENESIS v2
# Konvergensi deterministik: RPC-probe -> tangkap cmdline -> KILL terverifikasi
# (RPC 8545 WAJIB mati) -> patch template (all-zero + platoTime=0) -> geth init
# ulang semua node (nodekey dipertahankan) -> restart via replay -> health check.
echo "[2b/9] UNIFY-GENESIS v2..."
UG_LOG="$OUT/genesis-unify.log"; : > "$UG_LOG"
UG_RPC="http://127.0.0.1:8545"
ug_up() {
  curl -s -m 2 -X POST -H 'Content-Type: application/json' \
    --data '{"jsonrpc":"2.0","method":"eth_blockNumber","params":[],"id":1}' \
    "$UG_RPC" 2>/dev/null | grep -q '"result"'
}
ug_ghash() {
  rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["0x0",false],"id":1}' \
    "$UG_RPC" | jq -r '.result.hash // "null"'
}

# (0) cluster mati total -> reset dulu (one-shot dari state apapun)
if ! ug_up; then
  echo "    RPC 8545 down -> bsc_cluster.sh reset dulu..."
  ( cd "$DEPLOY_DIR" && bash ./bsc_cluster.sh reset ) >>"$UG_LOG" 2>&1 \
    || { echo "FATAL: reset gagal — lihat $UG_LOG"; tail -20 "$UG_LOG"; exit 1; }
fi

# (1) tangkap cmdline geth utk replay (cwd via /proc)
UG_REPLAY="$WORKDIR/validator-cmds.txt"; : > "$UG_REPLAY"
ps -eo pid=,args= 2>/dev/null | grep -F geth | grep -v grep | while read -r upid ucmd; do
  ucwd=$(readlink "/proc/$upid/cwd" 2>/dev/null || echo "$DEPLOY_DIR")
  printf '%s\t%s\n' "$ucwd" "$ucmd" >> "$UG_REPLAY"
done
echo "    proses geth tertangkap: $(wc -l < "$UG_REPLAY")"
if ug_up && [ ! -s "$UG_REPLAY" ]; then
  echo "FATAL: RPC hidup tapi proses geth tidak tertangkap (cmdline tak terduga)."
  echo "  Kirim output: ps -eo pid=,args= | grep -i geth"
  exit 1
fi

# (2) KILL terverifikasi — RPC 8545 WAJIB mati sebelum re-init
UG_PRE=$(ug_ghash); echo "    genesis pra-kill : $UG_PRE"
for pat in 'node-deploy/.local/node' 'node-deploy/bin/geth'; do
  pkill -f "$pat" 2>/dev/null || true
done
if command -v ss >/dev/null 2>&1; then
  for uport in 8545 8547 8549 30311 30312 30313; do
    for upid in $(ss -ltnpH "sport = :$uport" 2>/dev/null | grep -oP 'pid=\K[0-9]+' | sort -u); do
      kill "$upid" 2>/dev/null || true
    done
  done
fi
UG_DEAD=0
for i in $(seq 1 20); do
  ug_up || { UG_DEAD=1; break; }
  pkill -9 -f geth 2>/dev/null || true
  sleep 1
done
if [ "$UG_DEAD" != "1" ]; then
  echo "FATAL: validator tidak bisa dihentikan (RPC 8545 masih hidup) — kirim $UG_LOG"; exit 1
fi
echo "    validator BERHENTI (RPC 8545 down) — aman re-init"

# (3) surgery fresh + patch template (all-zero + PAKSA platoTime=0)
cat > "$DEPLOY_DIR/genesis_surgery.py" <<'SURGV2'
import json, sys
p = sys.argv[1]
g = json.load(open(p)); c = g.setdefault("config", {})
for k in list(c.keys()):
    if k.endswith("Time"): c[k] = 0
c["platoTime"] = 0
json.dump(g, open(p, "w"), indent=2)
print("[surgery v2] all Time=0, platoTime=0")
SURGV2
python3 "$DEPLOY_DIR/genesis_surgery.py" "$DEPLOY_DIR/genesis/genesis.json" >>"$UG_LOG" 2>&1 \
  || { echo "FATAL: surgery gagal — lihat $UG_LOG"; exit 1; }
jq '.config.platoTime = 0' "$DEPLOY_DIR/genesis/genesis.json" > "$DEPLOY_DIR/genesis/.g.tmp" \
  && mv "$DEPLOY_DIR/genesis/.g.tmp" "$DEPLOY_DIR/genesis/genesis.json" \
  || { echo "FATAL: jq platoTime gagal"; exit 1; }
echo "    template patched : platoTime=$(jq -r '.config.platoTime' "$DEPLOY_DIR/genesis/genesis.json") (harus 0)"

# (4) re-init SEMUA node dari template (nodekey dipertahankan => enode stabil)
UG_GETH="$DEPLOY_DIR/bin/geth"
[ -x "$UG_GETH" ] || UG_GETH="$(find "$DEPLOY_DIR" -maxdepth 4 -type f -name geth -perm -u+x 2>/dev/null | head -n1)"
{ [ -n "${UG_GETH:-}" ] && [ -x "$UG_GETH" ]; } || UG_GETH="$(command -v geth || true)"
[ -n "${UG_GETH:-}" ] && [ -x "$UG_GETH" ] || { echo "FATAL: binary geth tidak ditemukan"; exit 1; }
UG_N=0
for und in "$DEPLOY_DIR"/.local/node*/; do
  und="${und%/}"; [ -d "$und" ] || continue
  UG_N=$((UG_N+1))
  [ -f "$und/geth/nodekey" ] && cp "$und/geth/nodekey" "$und/.nk.keep"
  rm -rf "$und/geth"
  cp "$DEPLOY_DIR/genesis/genesis.json" "$und/genesis.json"
  "$UG_GETH" init --datadir "$und" "$und/genesis.json" >>"$UG_LOG" 2>&1 \
    || { echo "FATAL: geth init gagal: $und"; tail -10 "$UG_LOG"; exit 1; }
  [ -f "$und/.nk.keep" ] && mv -f "$und/.nk.keep" "$und/geth/nodekey"
done
[ "$UG_N" -ge 1 ] || { echo "FATAL: .local/node* tidak ditemukan"; exit 1; }
echo "    re-init OK: $UG_N node (nodekey dipertahankan)"

# (5) restart: replay cmdline persis (fallback: bsc_cluster.sh start)
if [ -s "$UG_REPLAY" ]; then
  while IFS=$'\t' read -r rcwd rcmd; do
    [ -n "$rcmd" ] || continue
    ( cd "$rcwd" 2>/dev/null || cd "$DEPLOY_DIR"; nohup bash -c "$rcmd" >>"$UG_LOG" 2>&1 & )
  done < "$UG_REPLAY"
  echo "    restart via replay: $(wc -l < "$UG_REPLAY") proses"
else
  ( cd "$DEPLOY_DIR" && bash ./bsc_cluster.sh start ) >>"$UG_LOG" 2>&1 || true
  echo "    restart via fallback: bsc_cluster.sh start"
fi
UG_UP2=0
for i in $(seq 1 90); do ug_up && { UG_UP2=1; break; }; sleep 2; done
if [ "$UG_UP2" != "1" ]; then
  echo "FATAL: validator tidak bangkit pasca re-init — kirim $UG_LOG"; tail -20 "$UG_LOG"; exit 1
fi

# (6) health + hash pasca-restart + PIN genesis utk victim
UG_HEAD=-1
for i in $(seq 1 60); do
  UG_HEAD=$(jnum "$UG_RPC" latest)
  [ "$UG_HEAD" -ge 1 ] 2>/dev/null && break
  sleep 2
done
UG_POST=$(ug_ghash)
UG_PEERS=$(rpc_raw '{"jsonrpc":"2.0","method":"net_peerCount","params":[],"id":1}' "$UG_RPC" | jq -r '.result // "0x0"')
echo "    genesis pasca-restart: $UG_POST  (pra-kill: $UG_PRE)"
echo "    head=$UG_HEAD peers=$UG_PEERS"
[ "$UG_PEERS" = "0x0" ] && echo "    WARN: peers=0 (beri ~30s; menetap? cek $UG_LOG)"
GENESIS_JSON="$DEPLOY_DIR/genesis/genesis.json"
echo "    PIN victim genesis: $GENESIS_JSON"

'''

ANCHOR = "# ---------------------------------------------------------------- [3/9] discovery adaptif"
if "[2b/9] UNIFY-GENESIS v2" not in s:
    assert ANCHOR in s, "anchor [3/9] tidak ditemukan"
    s = s.replace(ANCHOR, BLOCK + ANCHOR, 1)
    done.append("[+] [2b/9] UNIFY-GENESIS v2 di-inject (kill-verify + replay + fallback reset)")

old = """  Fix: ./poc.sh clean && pkill -f 'node-deploy/.local/node'; CLUSTER_RESET=1 ./poc.sh"""
new = """  Jalankan ulang ./poc.sh (fase [2b] re-konvergensi otomatis).
  Berulang? kirim audit-out/genesis-unify.log + jq -c '.config' poc-attack/node-deploy/genesis/genesis.json"""
if old in s:
    s = s.replace(old, new); done.append("[+] pesan FATAL mismatch di-update")

p.write_text(s)
print("\n".join(done) if done else "sudah terpatch (idempotent)")
