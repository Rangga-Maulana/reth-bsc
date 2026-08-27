#!/usr/bin/env python3
import pathlib, shutil, datetime
p = pathlib.Path("poc.sh"); s = p.read_text()
shutil.copy(p, "poc.sh.bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
if "block8group=1M" in s:
    raise SystemExit("v9 sudah terpatch")
done = []

# (1) surgery v9: kelompok block-8 -> 1.000.00x (staggered, jaga urutan fork).
#     Menghapus transisi withdrawals+mode-ms di blok 8; platoBlock:7 tetap.
A1 = 'print("[surgery v6] mode=%r ft=%d (wall+7200)" % (mode, ft))'
assert A1 in s, "anchor surgery print v6 hilang"
N1 = ('_b8 = ("berlinBlock", "londonBlock", "hertzBlock", "hertzfixBlock", "pragueBlock")\n'
      'for _i, k in enumerate(_b8):\n'
      '    c[k] = 1000000 + _i\n'
      'print("[surgery v9] mode=%r ft=%d (wall+7200) block8group=1M" % (mode, ft))')
s = s.replace(A1, N1, 1); done.append("[+] surgery v9: block8group -> 1.000.00x")

# (2) fix_node_deploy: sed hardforkTime runtime -> +7200 (maxwell/fermi off)
A2 = """  sed -i 's/xargs kill/xargs -r kill/' "$DEPLOY_DIR/bsc_cluster.sh\""""
assert A2 in s, "anchor fix_node_deploy hilang"
N2 = A2 + r'''
  # v9: fork-time override RUNTIME (start_node --override.*) -> future.
  # Bukti diag: flag = init+30s; blok 8/9/10 sub-detik = maxwell/fermi aktif
  # (ms-timestamp + interval 1.5s) -> stall blok-9 & divergensi fork-ID.
  grep -q 'PASSED_FORK_DELAY} + 7200' "$DEPLOY_DIR/bsc_cluster.sh" || \
    sed -i 's|passedHardforkTime=$(expr $(date +%s) + ${PASSED_FORK_DELAY})|passedHardforkTime=$(expr $(date +%s) + ${PASSED_FORK_DELAY} + 7200)|' "$DEPLOY_DIR/bsc_cluster.sh"'''
s = s.replace(A2, N2, 1); done.append("[+] fix_node_deploy: sed hardforkTime +7200")

# (3) gate: tunggu head >= 8 (melewati titik flip lama) sebelum scan
r1 = '[ "$UGH" -ge 2 ] 2>/dev/null && break'
r2 = 'if ! [ "$UGH" -ge 2 ] 2>/dev/null; then'
assert r1 in s and r2 in s, "anchor head-wait v6 hilang"
s = s.replace(r1, '[ "$UGH" -ge 8 ] 2>/dev/null && break', 1)
s = s.replace(r2, 'if ! [ "$UGH" -ge 8 ] 2>/dev/null; then', 1)
done.append("[+] [2c] gate: tunggu head>=8")

# (4) ganti cek latest-only (UGW) -> scan SEMUA blok 1..12 + head
a = s.index("  UGW=$(rpc_raw")
b = s.index("blok PRE-FT (clean)", a); b = s.index("\n", b) + 1
SCAN = r'''  UG_DIRTY=-1; UG_DWHAT=""; UG_LIST="$(seq 1 12)"
  [ "$UGH" -gt 12 ] && UG_LIST="$UG_LIST $UGH"
  for bn in $UG_LIST; do
    bhex=$(printf '0x%x' "$bn")
    bw=$(rpc_raw "{\"jsonrpc\":\"2.0\",\"method\":\"eth_getBlockByNumber\",\"params\":[\"$bhex\",false],\"id\":1}" \
      "http://127.0.0.1:8545" | jq -r '.result | if . == null then "" elif (.withdrawals | type) == "array" then "withdrawals" elif ((.blobGasUsed // .excessBlobGas) != null) then "blob" else "clean" end' 2>/dev/null)
    if [ -n "$bw" ] && [ "$bw" != "clean" ]; then UG_DIRTY=$bn; UG_DWHAT="$bw"; break; fi
  done
  if [ "$UG_DIRTY" -ge 0 ] 2>/dev/null; then
    echo "FATAL: field post-merge ($UG_DWHAT) muncul mulai blok $UG_DIRTY — transisi mid-chain masih aktif."
    echo "  Sumber: block-fork (cek surgery block8group) atau --override time (cek nilai flag)."
    echo "  Kirim: ps -eo args | grep -F config.toml | grep -v grep  +  jq -c '.config' $DEPLOY_DIR/genesis/genesis.json"
    exit 1
  fi
  echo "    validator: mining OK (head=$UGH), blok 1..12 PRE-FT (clean) — tanpa transisi mid-chain"
'''
s = s[:a] + SCAN + s[b:]
done.append("[+] [2c] gate: scan blok 1..12+head (ganti latest-only)")

# (5) cek NILAI flag --override (flag selalu ada; nilainya tak boleh masa lalu)
A5 = 'GENESIS_JSON="$DEPLOY_DIR/genesis/genesis.json"'
assert s.count(A5) == 1, f"anchor pin GENESIS_JSON: {s.count(A5)} kemunculan"
FLAGCHK = r'''# v9: flag --override.<forktime> SELALU ada (start_node menyetelnya);
# yang dicek NILAINYA — tidak boleh <= sekarang.
UG_NOW=$(date +%s)
UG_PAST=$(ps -eo args 2>/dev/null | grep -F 'config.toml' | grep -v grep \
  | grep -oE -- '--override\.(passedforktime|lorentz|maxwell|fermi|osaka|mendel|pasteur) [0-9]+' \
  | awk -v now="$UG_NOW" '$2 <= now {print}' | head -n 3)
if [ -n "$UG_PAST" ]; then
  echo "FATAL: --override fork-time masa lalu masih aktif:"; echo "$UG_PAST"
  echo "  (sed hardforkTime +7200 tidak diterapkan?) — kirim: ps -eo args | grep -F config.toml | grep -v grep"
  exit 1
fi
echo "    flag check OK — semua --override fork-time future"

'''
s = s.replace(A5, FLAGCHK + A5, 1)
done.append("[+] [2c]: cek NILAI --override fork-time")

# (6) marker v6 -> v9: paksa reset sekali (chain lama ter-bake transisi blok 8)
n = s.count(".cluster-ok-v6"); assert n >= 1, "marker v6 tidak ditemukan"
s = s.replace(".cluster-ok-v6", ".cluster-ok-v9")
done.append(f"[+] marker v6 -> v9 ({n} lokasi)")

p.write_text(s)

# (7) patch bsc_cluster.sh LANGSUNG sekarang (tidak menunggu run berikutnya)
bsc = pathlib.Path("poc-attack/node-deploy/bsc_cluster.sh")
if bsc.exists():
    t = bsc.read_text()
    if "PASSED_FORK_DELAY} + 7200" in t:
        done.append("[=] bsc_cluster.sh sudah +7200")
    else:
        old = "passedHardforkTime=$(expr $(date +%s) + ${PASSED_FORK_DELAY})"
        if old in t:
            bsc.write_text(t.replace(
                old,
                "passedHardforkTime=$(expr $(date +%s) + ${PASSED_FORK_DELAY} + 7200)", 1))
            done.append("[+] bsc_cluster.sh: passedHardforkTime -> +7200 (langsung)")
        else:
            done.append("[!] baris passedHardforkTime tak ditemukan — sed runtime akan mencoba lagi")
print("\n".join(done))
