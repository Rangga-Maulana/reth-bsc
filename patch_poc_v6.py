#!/usr/bin/env python3
import pathlib, shutil, datetime
p = pathlib.Path("poc.sh"); s = p.read_text()
shutil.copy(p, "poc.sh.bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
done = []

def rep(old, new, tag):
    global s
    if new in s and old not in s:
        done.append(f"[=] {tag} (sudah)"); return
    assert old in s, f"ANCHOR HILANG: {tag}"
    s = s.replace(old, new, 1); done.append(f"[+] {tag}")

# (1) surgery v6: ft = WALL CLOCK + 2 jam (bukan timestamp template!)
rep("ft = ts + 3600 if ts > 0 else int(time.time()) + 3600",
    "# v6: ft harus future relatif thd SELURUH run (wall clock), bukan ts template.\n"
    "# Empirik 08:39 & 16:48: ft lampau -> time-fork aktif sejak blok awal ->\n"
    "# fork ID geth vs reth divergen -> victim 0 peers tanpa WARN.\n"
    "ft = int(time.time()) + 7200",
    "surgery: ft = wall+7200")
rep('mode = os.environ.get("POC_SURGERY_MODE", "plato")',
    'mode = os.environ.get("POC_SURGERY_MODE", "-plato")',
    "surgery: default -plato")
rep('print("[surgery v4] mode=%r ft=%d" % (mode, ft))',
    'print("[surgery v6] mode=%r ft=%d (wall+7200)" % (mode, ft))',
    "surgery: label v6")

# (2) marker v6 -> paksa re-init sekali (chain lama baked dengan ft lama)
rep('MARK="$DEPLOY_DIR/.cluster-ok"', 'MARK="$DEPLOY_DIR/.cluster-ok-v6"',
    "marker -> v6")
rep('> "$DEPLOY_DIR/.cluster-ok"', '> "$DEPLOY_DIR/.cluster-ok-v6"',
    "marker fresh-branch -> v6")

# (3) [2c]: gate MINING + gate PRE-FT (blok tanpa field post-merge)
OLD3 = '''  [ "$UGOK" = "1" ] || { echo "FATAL: cluster tidak bangkit — kirim $OUT/deploy-reset.log"; exit 1; }
  MH=$(m_blk0)'''
NEW3 = '''  [ "$UGOK" = "1" ] || { echo "FATAL: cluster tidak bangkit — kirim $OUT/deploy-reset.log"; exit 1; }
  UGH=-1
  for i in $(seq 1 60); do
    UGH=$(jnum "http://127.0.0.1:8545" latest)
    [ "$UGH" -ge 2 ] 2>/dev/null && break
    sleep 2
  done
  if ! [ "$UGH" -ge 2 ] 2>/dev/null; then
    echo "FATAL: validator tidak menambang (head=$UGH setelah 120s) — kirim $OUT/deploy-reset.log"; exit 1
  fi
  UGW=$(rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["latest",false],"id":1}' \\
    "http://127.0.0.1:8545" | jq -r '.result | if (.withdrawals | type) == "array" then "withdrawals" elif ((.blobGasUsed // .excessBlobGas) != null) then "blob" else "clean" end' 2>/dev/null)
  if [ "$UGW" != "clean" ]; then
    echo "FATAL: blok validator membawa field post-merge (${UGW:-RPC/jq gagal}) → time-fork aktif."
    echo "  Ini penyebab 0-peers (fork ID divergen). ft harus future — cek genesis_surgery.py v6."
    exit 1
  fi
  echo "    validator: mining OK (head=$UGH), blok PRE-FT (clean) — fork ID kompatibel"
  MH=$(m_blk0)'''
rep(OLD3, NEW3, "[2c]: gate mining + pre-FT")

# (4) echo cluster OK sertakan head
rep('echo "    cluster OK: genesis=$MH platoTime=$PT (winner=$WINNER)"',
    'echo "    cluster OK: genesis=$MH head=$UGH platoTime=$PT (winner=$WINNER)"',
    "[2c]: echo head")

# (5) RUST_LOG: visibility status/disconnect eth-wire
rep('RUST_LOG_VAL="info,net=debug,bsc_protocol=debug',
    'RUST_LOG_VAL="info,net=debug,net::eth-wire=debug,net::session=debug,bsc_protocol=debug',
    "RUST_LOG +eth-wire/session")

# (6) [5/9] FATAL: dump state validator + grep disconnect victim
rep('  echo "--- genesis hash victim vs miner(8545):"',
    '''  echo "--- validator(8545) head/peers/post-merge:"
  rpc_raw '{"jsonrpc":"2.0","method":"eth_blockNumber","params":[],"id":1}' "http://127.0.0.1:8545"; echo
  rpc_raw '{"jsonrpc":"2.0","method":"net_peerCount","params":[],"id":1}' "http://127.0.0.1:8545"; echo
  rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["latest",false],"id":1}' "http://127.0.0.1:8545" \\
    | jq -r '.result | if (.withdrawals | type) == "array" then "post-merge AKTIF (fork-ID divergen!)" else "clean" end' 2>/dev/null
  echo "--- victim log (disconnect/status/forkid):"
  if [ -n "$VICTIM_PID" ] && [ -f "$OUT/victim.log" ]; then
    grep -iE 'disconnect|fork.?id|useless|banned|removing|status' "$OUT/victim.log" | tail -30
  else
    docker logs "$VICTIM_CTR" 2>&1 | grep -iE 'disconnect|fork.?id|useless|banned|removing|status' | tail -30
  fi
  echo "--- genesis hash victim vs miner(8545):"''',
    "[5/9] FATAL: dump validator + disconnect")

# (7) attacker: hard timeout 15m (chain stall = attacker hang tanpa ini)
rep('"$ATTACKER_BIN" 2>&1 | tee "$OUT/attack-transcript.log"',
    'timeout 900 "$ATTACKER_BIN" 2>&1 | tee "$OUT/attack-transcript.log"',
    "attacker: timeout 900s")
rep('  echo "HASIL: attacker exit=${ARC:-3} (anomali) — baca $OUT/attack-transcript.log"',
    '''  echo "HASIL: attacker exit=${ARC:-3} (anomali) — baca $OUT/attack-transcript.log"
  [ "${ARC:-3}" = "124" ] && echo "  (124=timeout 15m: chain victim stall? grep -c 'backoff period' $OUT/victim-final.log)"''',
    "summary: catatan 124")

# (8) hint diagnosa tambahan utk stall backoff
rep('''  echo "  3) grep 'Succeed to update fork choice' $OUT/victim-final.log — jalur import-path aktif?"''',
    '''  echo "  3) grep 'Succeed to update fork choice' $OUT/victim-final.log — jalur import-path aktif?"
  echo "  4) grep -c 'backoff period' $OUT/victim-final.log — >0: victim mentok blok wiggle (parity ramanujan)"''',
    "summary: hint stall")

# (9) [6/9]: bukti attestation (panjang extraData blok validator)
rep('echo "[7/9] BEFORE snapshot:"',
    '''ATST=$(rpc_raw '{"jsonrpc":"2.0","method":"eth_getBlockByNumber","params":["latest",false],"id":1}' \\
  "http://127.0.0.1:8545" | python3 -c "
import sys,json
try:
    r=json.load(sys.stdin).get('result') or {}
    e=r.get('extraData','')
    print((len(e)-2)//2)
except Exception:
    print(-1)" 2>/dev/null || echo -1)
echo "    attestation: extraData blok latest validator = ${ATST}B (>~250 = attestation ada; <160 = validator tanpa vote-keys)"

echo "[7/9] BEFORE snapshot:"''',
    "[6/9]: cek extraData")

p.write_text(s)
print("\\n".join(done))
