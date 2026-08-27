#!/usr/bin/env python3
import pathlib, shutil, datetime
p = pathlib.Path("poc.sh"); s = p.read_text()
shutil.copy(p, "poc.sh.bak-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
if "block8group=1M" in s: raise SystemExit("v8 sudah terpatch")
done = []

def rep(old, new, tag):
    global s
    assert old in s, f"ANCHOR HILANG: {tag}"
    s = s.replace(old, new, 1); done.append(f"[+] {tag}")

# (1) surgery v8: dorong kelompok block-8 (berlin/london/hertz/hertzfix/prague)
#     ke 1.000.000 -> TIDAK ADA transisi block-8 sama sekali. platoBlock:7 tetap.
rep('print("[surgery v6] mode=%r ft=%d (wall+7200)" % (mode, ft))',
    'for k in ("berlinBlock", "londonBlock", "hertzBlock", "hertzfixBlock", "pragueBlock"):\n'
    '    c[k] = 1000000\n'
    'print("[surgery v8] mode=%r ft=%d (wall+7200) block8group=1M" % (mode, ft))',
    "surgery: block8group -> 1M")

# (2) fix_node_deploy: + sed utk fork-time runtime -> future (fresh clone aman)
rep("""  sed -i 's/xargs kill/xargs -r kill/' "$DEPLOY_DIR/bsc_cluster.sh\"""",
    """  sed -i 's/xargs kill/xargs -r kill/' "$DEPLOY_DIR/bsc_cluster.sh"
  # v8: fork-time override RUNTIME (start_node --override.*) -> future.
  grep -q 'PASSED_FORK_DELAY} + 7200' "$DEPLOY_DIR/bsc_cluster.sh" || \\
    sed -i 's|passedHardforkTime=$(expr $(date +%s) + ${PASSED_FORK_DELAY})|passedHardforkTime=$(expr $(date +%s) + ${PASSED_FORK_DELAY} + 7200)|' "$DEPLOY_DIR/bsc_cluster.sh\"""",
    "fix_node_deploy: sed hardforkTime +7200")

# (3) ganti cek flag v7 (semua --override = FATAL) -> cek NILAI fork-time past
rep("""# v7: proses geth hidup tidak boleh membawa flag --override
UG_FLG=$(ps -eo args 2>/dev/null | grep -F 'config.toml' | grep -v grep | grep -c -- '--override')
if [ "${UG_FLG:-0}" != "0" ]; then
  echo "FATAL: geth berjalan dengan flag --override (time-fork via flag, bukan config.toml)."
  echo "  Kirim: ps -eo args | grep -F config.toml | grep -v grep"
  exit 1
fi""",
    """# v8: flag --override.<forktime> boleh ada — NILAINYA tidak boleh masa lalu
UG_NOW=$(date +%s)
UG_PAST=$(ps -eo args 2>/dev/null | grep -F 'config.toml' | grep -v grep \\
  | grep -oE -- '--override\\.(passedforktime|lorentz|maxwell|fermi|osaka|mendel|pasteur) [0-9]+' \\
  | awk -v now="$UG_NOW" '$2 <= now {print}' | head -n 3)
if [ -n "$UG_PAST" ]; then
  echo "FATAL: --override fork-time masa lalu masih aktif:"; echo "$UG_PAST"
  echo "  (sed hardforkTime gagal?) — kirim: ps -eo args | grep -F config.toml | grep -v grep"
  exit 1
fi""",
    "cek --override: nilai-based")

# (4) marker v6 -> v8 (paksa reset sekali; chain lama ter-bake transisi blok 8)
n = s.count(".cluster-ok-v6"); s = s.replace(".cluster-ok-v6", ".cluster-ok-v8")
done.append(f"[+] marker -> v8 ({n} lokasi)")

p.write_text(s)

# (5) patch bsc_cluster.sh LANGSUNG sekarang (tidak menunggu run berikutnya)
bsc = pathlib.Path("poc-attack/node-deploy/bsc_cluster.sh")
if bsc.exists():
    t = bsc.read_text()
    if "PASSED_FORK_DELAY} + 7200" in t:
        done.append("[=] bsc_cluster.sh sudah +7200")
    else:
        old = "passedHardforkTime=$(expr $(date +%s) + ${PASSED_FORK_DELAY})"
        if old in t:
            bsc.write_text(t.replace(old, old[:-1] + " + 7200)", 1))
            done.append("[+] bsc_cluster.sh: passedHardforkTime -> +7200 (langsung)")
        else:
            done.append("[!] baris passedHardforkTime tak ditemukan di bsc_cluster.sh")
print("\n".join(done))
