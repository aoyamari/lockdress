# Lockdress — Pre-night ready (W1–W5)

Tanggal: 19 Des 2026, ±09:20–10:00 UTC. Semua angka di bawah berasal dari run nyata di VPS yang sama (PG 16, port 55432).
Bukti: `notes/raw/pre-night/`. Commit: `c273900` (merge PR #2), `447653c` (W1–W4), `9eb4788` (perbaikan Sonar S8705).

## Ringkasan

| # | Perbaikan | Status | Bukti |
|---|---|---|---|
| W1 | Evidence + provenance + heartbeat + verifier | **DONE** | `start` event mencatat git HEAD dan sha256 24 file `corpus/*/*.py` (6 `tirion_rewrite.py`). Tiap step mencatat `ms` dan `disk_free_gb`, crash diberi label `injected_crash: true`. Heartbeat masuk ke `night/smoke-w1w5` (3 commit). `verify.json` ok |
| W2 | Tirion di dalam loop malam | **DONE** | 2/2 run `completed`. Kandidat `different` → verifier 2 clone + 3 profil **ok** (0 diff, wait 0 ms). Biaya $0,0112. `corpus/` tidak tersentuh |
| W3 | Deadline guard + supervisor | **DONE** | Deadline sudah lewat: 26 step `{"skipped":"deadline"}` → report + verify → `succeeded`. Kill -9 node → supervisor resume dalam 15 s → `succeeded`, 0 step selesai yang diulang |
| W4 | README de-risk | **DONE** | Jalur teruji `judge-run.sh` di atas. Bagian "Honest notes": Docker belum di-build, orchestrator di luar `sonar.sources`, `pgbench -d`, PR #1, PR #5 = control test, red→green organik `68a61bd`→`5b49c53` |
| W5 | Bukti positif merge gate | **DONE** | Check-run `SonarCloud Code Analysis` PR #2 @`cb8574b` = success / Quality Gate passed (`pr2-gate-before-merge.json`). Hanya PR #2 yang di-merge (`c273900`, merge commit), dan CI + QG di commit itu hijau. PR #1, #3, #4, #5 tetap open |

Verifikasi akhir: pytest **73/73**, npm test hijau (coverage 100%), coverage modul baru 97–99%, secret scan 0 hit.
Sonar QG `main` @`9eb4788` = **OK** (new coverage 94,6%, security A, hotspot 100% reviewed).

## W1 — Evidence, provenance, heartbeat, verifier

- **Heartbeat** (`lockdress_py/heartbeat.py`, step `heartbeat__i<N>` + heartbeat `final` setelah workflow selesai):
  memakai git plumbing murni. Index dan working tree `main` tidak disentuh, dan tidak perlu worktree di `/tmp`.
  Isinya hanya `runs/<name>/{ledger,events}.jsonl` (+ `morning-report.md`, `night.json`, `verify.json` setelah ada),
  **tidak pernah** `i<N>/`. Branch hanya maju (parent = heartbeat sebelumnya) dan tidak pernah di-force push. Push gagal
  dicatat sebagai event `heartbeat` dengan `pushed:false`, run jalan terus, dan heartbeat berikutnya ikut mendorong
  commit yang tertunda (ada unit test-nya, termasuk remote mati lalu hidup lagi dan clone baru yang melanjutkan branch).
- **Sonar:** push pertama (`447653c`) membuat QG `main` merah karena `pythonsecurity:S8705` (argumen CLI masuk ke argv
  git). Diperbaiki di kode (`9eb4788`), tidak di-accept: ref dan objek commit lewat stdin (`cat-file --batch-check`,
  `hash-object -t commit`, `update-ref --stdin`), refspec push/fetch lewat env `GIT_CONFIG_*`, remote konstanta `origin`.
  QG kembali OK. Semua heartbeat smoke memakai kode yang sudah diperbaiki (heartbeat pertama jalan setelah perbaikan).
- **`scripts/verify-run.py`** (logika di `lockdress_py/verify_run.py`): wall clock, busy ratio (target ≥ 95%), gap
  terbesar (< 120 s), step unik, duplikat `done` (harus 0), dan 0 `sleep`/`setTimeout`/`setInterval` di
  `orchestrator/*.mjs` + `lockdress_py/night.py`. Juga melaporkan crash injeksi, skip deadline, biaya Tirion, heartbeat,
  dan provenance. Hasil ditulis ke `verify.json`. `--strict` = exit 1 kalau ada cek gagal (tidak dipakai di dalam
  workflow, supaya verdict yang buruk tidak mematikan run).
- **Commit ringkasan ke `main`:** `scripts/commit-run-summary.sh <name>` force-add **hanya** 5 file kecil dan menolak kalau
  ada file lain yang ter-stage. Commit lokal saja, tanpa push. `.gitignore` tidak diubah.

## Smoke test `2026-12-19-smoke-w1w5` (2 iterasi, 100k, Tirion live, heartbeat)

Perintah: `scripts/run-night-supervised.sh --foreground --name 2026-12-19-smoke-w1w5 --iterations 2 --scale 100k --heartbeat-branch night/smoke-w1w5`

| metrik | hasil |
|---|---|
| status | **succeeded**, supervisor attempt 1, 0 restart, 0 step gagal |
| step | 31 event, 31 unik (24 entry, 1 crash, 2 Tirion, 2 heartbeat, report, verify) |
| wall / busy | 976,2 s / 975,5 s → **busy ratio 99,92%** |
| gap terbesar | **0,12 s** |
| duplikat `done` | **0** |
| `sleep` di jalur malam | **0** |
| crash injeksi | 1 (`c01` client-check + postmaster, verdict PASS) |
| Tirion | i1 `c01`: completed, 45k/2,1k token, $0,0026, different → verifier ok. i2 `c02`: completed, 44k/10,6k token, $0,0087, different → verifier ok |
| heartbeat | `47c604d` (i1) → `086995a` (i2) → `273a0e3` (final, 5 file), semua `pushed:true` |
| provenance | `git_head` 447653c, `git_dirty` false, 24 file corpus, 6 `tirion_rewrite.py` |
| disk | 13,14 → 13,07 GB (run dir 57 MB), 0 clone `ldnight_*` yatim |

Morning report: 12 migration × 2 iterasi. Temuan "went wrong" sama dengan Day 2: c07–c09 `needs-human`, c11 "safe" tapi
memblokir 17–20 detik, squawk luput di c09/c11.

Kedua kandidat Tirion segar **berbeda byte** dari rewrite yang diterima, tapi lolos verifier. Artinya rewrite Tirion
tidak deterministik, namun hasilnya tetap konsisten aman. Inilah yang sekarang diukur tiap malam.

## Uji tambahan W3

- **Deadline sudah lewat** (`2026-12-19-deadline-w3`, 2 iterasi, deadline = sekarang − 1): 26 step entry/Tirion tercatat
  `{"skipped":"deadline"}`, lalu report + verify jalan dan hasilnya `succeeded`, `verify.json ok`.
- **Supervisor + kill -9** (`2026-12-19-supervisor-w3`, 3 entry, Tirion off): supervisor di-detach (`setsid`, SID baru),
  node di-kill -9 di tengah `c12` → rc 137 → resume 15 s kemudian → `succeeded`. Audit ledger: 0 step selesai diulang,
  1 step terputus (`c12`) diulang, 0 clone yatim. `verify.json` run ini **`ok: false`** (busy ratio 75%, gap 20 s) karena
  backoff 15 s + step yang dibunuh di run yang total wall-nya cuma 82 s. Verifier memang seharusnya menandai jeda ini. Di
  run 6,5 jam, satu restart setara ±0,1% busy ratio.

## Catatan jujur / risiko untuk malam ini

- Deadline dicek **di awal step**, jadi step terakhir bisa melewati deadline paling lama 1 step (@1M: entry ±1 menit,
  Tirion + verifier ±3–4 menit).
- Perkiraan: Day 2 = ±505 s per iterasi @1M. Tirion + verifier @1M menambah ±3–4 menit per iterasi, jadi dalam 6,5 jam
  diperkirakan **±30–33 dari 60 iterasi** selesai. Sisanya dicatat `skipped: deadline` (memang begitu desainnya).
- Biaya Tirion: ±$0,003–0,009 per iterasi → ±$0,1–0,3 per malam. Satu panggilan per iterasi, tanpa retry.
- Omega mencetak `OMEGA_WORKFLOW_TOOL_JOURNAL_ABSENT` (tool call diulang saat resume). Ini memang diharapkan, karena
  idempotensinya dijamin ledger (0 step selesai diulang di uji supervisor).
- Branch `night/smoke-w1w5` sengaja **dibiarkan** di GitHub sebagai bukti heartbeat (hapus dengan
  `git push origin --delete night/smoke-w1w5` kalau mau rapi).
- Dockerfile tetap belum di-build (VPS tanpa Docker). Hal ini tertulis di README.

## Perintah run nyata (BELUM dijalankan, menunggu aba-aba)

```sh
cd ~/lockdress && LOCKDRESS_NIGHT_DEADLINE_EPOCH=$(( $(date +%s) + 23400 )) scripts/run-night-supervised.sh --name 2026-12-20 --iterations 60 --scale 1m --heartbeat-branch night/2026-12-20
```

Pantau: `tail -f runs/2026-12-20/supervisor.log`, `tail -1 runs/2026-12-20/events.jsonl`, `git ls-remote origin night/2026-12-20`.
Stop: `kill -TERM "$(cat runs/2026-12-20/supervisor.pid)"`. Setelah selesai: `scripts/commit-run-summary.sh 2026-12-20`.
