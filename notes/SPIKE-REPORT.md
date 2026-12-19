# Lockdress: laporan spike 3 gate

Tanggal: 19 Des 2026, 04:25–04:50 UTC. VPS Linux x86-64, Node 22.23.4, Python 3.12 (CI) / 3.14 (lokal, venv `uv`), PostgreSQL 16.16, Alembic 1.20.1, psycopg 3.3.10, Tirion 0.5.0.983, Omega CLI 1.5.0.
Repo: https://github.com/aoyamari/lockdress (publik, MIT). Proyek Sonar: `aoyamari_lockdress` (org `aoyamari`, plan FREE).
Bukti mentah (tanpa token) ada di `notes/raw/`. Log run lengkap ada di `runs/` (di-gitignore).

## Ringkasan

| Gate | Hasil | Catatan singkat |
|---|---|---|
| 1 · Sonar PR pre-merge | **PASS** | Check-run SonarCloud muncul di head SHA PR #1 sebelum merge. Gate berubah jadi **failed** setelah ada bug baru. Kedua API mengembalikan data |
| 2 · PG16 + Alembic + crash | **PASS** | Blocking 8.000–8.700 backend-ms turun ke **0**. Fingerprint v1 dan v2 identik. Index invalid sesudah crash terdeteksi, di-drop, lalu retry idempoten |
| 3a · Tirion headless | **PARSIAL** | Rewrite benar dan lolos uji DB, tetapi `run_outcome=failed` karena Vertex 403 billing di giliran terakhir |
| 3b · Omega durable | **PASS dengan syarat** | Langkah 1 tidak diulang dan tidak ada proses yatim. Syaratnya ada checkpoint `approval` di antara langkah. Tanpa itu, `workflow run` CLI tidak menyimpan apa pun sebelum selesai |

## GATE 1: SonarQube Cloud PR analysis pre-merge

Setup: proyek dibuat lewat `api/alm_integration/provision_projects`, endpoint internal yang juga dipakai UI import, sehingga proyek ter-bind ke repo GitHub. Proyek yang dibuat dengan `api/projects/create` biasa **tidak ter-bind** (`autoscan/eligibility` → `PROJECT_NOT_BOUND`), dan tanpa binding tidak ada dekorasi PR. Automatic Analysis dimatikan (`POST api/autoscan/activation enable=false` → 200). CI memakai `SonarSource/sonarqube-scan-action@v9`, dan `SONAR_TOKEN` disimpan sebagai secret repo lewat `gh secret set` (nilai dikirim lewat stdin).

| Cek | Hasil | Bukti |
|---|---|---|
| Coverage lokal | TS 100% (node:test lcov), Python 93% (pytest-cov xml). Sonar menghitung **96.6%** | `notes/raw/g1-main-measures.json` |
| Analisis `main` #1 | SUCCESS, tetapi QG = `NONE` ("Quality Gate not computed", check-run `neutral`). Analisis pertama belum punya baseline new code | `g1-main-qg.json` |
| Analisis `main` #2 | **QG OK**, check-run "Quality Gate passed" | `g1-main-qg-2.json` |
| PR #1, commit 1 (S1481 + S2077 sengaja) | Check-run `success` di head `25b9798`, PR `OPEN`, `mergedAt:null`. **0 issue**: S1481 Python **tidak ada** di profil "Sonar way core", dan S2077 tidak terpicu karena `cursor` generik | `g1-pr-checkruns.json`, `g1-pr-issues.json` |
| PR #1, commit 3 (S1764 + S2077 via psycopg + TS S1854) | Check-run **`failure` "Quality Gate failed"** di head `6231c25` sebelum merge. `api/project_pull_requests/list` → 200, `qualityGateStatus: ERROR, bugs: 1`. `api/issues/search?pullRequest=1` → 200, `total 1`: `python:S1764 BUG MAJOR probe.py:6`. QG PR: `new_reliability_rating` 3 > 1 | `g1-pr-*-2.json` |
| Yang tidak terdeteksi | S2077 tidak terpicu walaupun memakai `psycopg.connect().execute(f"...")` (hotspots total 0). TS S1854 (dead store) juga tidak terpicu | `g1-pr-hotspots-2.json` |
| Job CI vs gate | Job `test-and-scan` **hijau** walaupun QG PR failed, karena scan action tidak menunggu gate secara default | `g1-pr-checkruns-2.json` |

Kesimpulan: di Free plan untuk proyek publik, analisis PR pre-merge, check-run pada head SHA, dan kedua API berfungsi. Respons tidak berisi 403 atau hasil kosong. PR #1 sengaja dibiarkan open dan **tidak di-merge**.

## GATE 2: Postgres 16 + Alembic CIC + two-clone proof + crash recovery

Setup: tidak ada Docker. Paket Postgres 16 tidak di-`apt install`: `.deb` di-ekstrak ke `pg/` (gitignored), jadi tidak ada cluster atau service sistem di 5432. Postgres menolak jalan sebagai root dan `/root` bermode 0700, jadi server dijalankan lewat `unshare --user --map-user=1000`: uid 1000 di namespace dipetakan ke root asli, dan semua file tetap di `~/lockdress`. Server mendengar di `127.0.0.1:55432` dengan `archive_mode=off`, `wal_level=minimal`, `max_wal_size=512MB`. Wrapper: `scripts/pg.sh`.

| Uji | Angka nyata | Hasil |
|---|---|---|
| Seed 100k baris + ANALYZE | **0,94 s** (19 MB) | PASS |
| Seed 1M baris (`generate_series`) + ANALYZE | **7,34 s** (123 MB) | PASS |
| `CREATE DATABASE … TEMPLATE` | 100k: **160 ms**, 1M: **599 ms** | PASS |
| `DROP DATABASE … WITH (FORCE)` | 74–99 ms, termasuk saat ada 1 sesi aktif di clone (sesi diputus, DB hilang) | PASS |
| Load v1 `op.create_index` (1M baris, pgbench 8 klien SELECT+UPDATE, sampler 100 ms) | Lock **ShareLock** di `orders`. Migrasi 2,3–2,8 s. Run 1/run 2: blocked **8.700 / 8.000 backend-ms**, 8 waiter sekaligus, wait tunggal maks **1.005 / 930 ms**, latensi txn maks **1.067 / 986 ms**, 8 txn > 500 ms | blocking terukur |
| Load v2 `autocommit_block()` + CIC | Lock **ShareUpdateExclusiveLock**. Migrasi 3,5–4,3 s (lebih lambat). Blocked **0 backend-ms**, 0 waiter, latensi maks **64 / 33 ms**, 0 txn > 100 ms | PASS (blocking turun 100%) |
| Clone `correct` v1 vs v2 (tanpa traffic) | schema_md5 `348e0fe7…` (12 baris katalog), data_md5 `e0fb6f73…` (1.000.000 baris), alembic_version `0001`, **identik** di kedua clone. Template tanpa index → `3c353636…` (fingerprint memang peka perubahan) | PASS |
| Crash (a1): `kill -9` client Alembic saat CIC, setting default | Backend **yatim tetap jalan** (`Lock:virtualxid`), lalu **menyelesaikan** index (valid) setelah blocker lepas. `alembic_version` **kosong** | lihat risiko #2 |
| Crash (a2): sama, dengan `client_connection_check_interval=500ms` | Backend mati dalam < 2 s, index **`indisvalid=f`** tertinggal | invalid terdeteksi |
| **Jebakan** retry naif v2 (`IF NOT EXISTS`) di atas index invalid | **rc=0, version=0001, index tetap invalid** (`NOTICE: already exists, skipping`) | bukti untuk produk |
| Pemulihan (a2) | stamp base → deteksi invalid → `DROP INDEX CONCURRENTLY` → retry #1 OK (valid) → retry #2 no-op OK. Fingerprint = `348e0fe7…` | PASS |
| Crash (b1): `pg_ctl stop -m immediate` saat CIC "waiting for writers" | Restart + crash recovery **1.338 ms**. Index `valid=f`, version kosong, client exit 1 (`PendingRollbackError`). Drop concurrently → retry → idempoten, fingerprint sama | PASS |
| Crash (b2): sama, saat "building index: scanning table" | Restart **899 ms**. Hasil dan pemulihannya sama dengan (b1) | PASS |

Script: `rehearsal/{seed.sql,fingerprint.sql,load_test.sh,sampler.py,summarize_load.py,crash_a.sh,crash_b.sh,recover.sh}`.

## GATE 3: Tirion headless + Omega durable smoke

### 3a · Tirion (`scripts/tirion-clean.sh`)
Env bersih: `env -i` hanya berisi PATH, HOME palsu (`runs/tirion/fakehome`), `TIRION_HOME=~/lockdress/tirion-home`, dan path file ADC. Tidak ada `GITHUB_TOKEN`/`SONAR_TOKEN`. Flag: `--access workspace --prompt-permission-mode fail-on-ask --shell-sandbox required --timeout 150 --max-model-requests 12`, model `vertex/google/gemini-3.5-flash`. (`--no-app` adalah opsi installer, sedangkan binary-nya dipakai dari `~/night-shift-stage0/bin`, hanya dibaca.)

| Run | Hasil |
|---|---|
| PONG | `completed`, rc 0, ~$0,0011 |
| Rewrite #1 | `read_slice`, lalu Vertex **403 "eligible paid billing account"**. Tidak ada edit, ~$0,019 |
| Rewrite #2 | `read_slice` → `apply_patch` (hanya file target) → 403 di giliran penutup. **Edit benar**: `autocommit_block()` + `CREATE INDEX CONCURRENTLY IF NOT EXISTS`, downgrade `DROP INDEX CONCURRENTLY IF EXISTS`. `run_outcome=failed`, rc 1, ~$0,030. Diff: `notes/raw/g3-tirion-rewrite.diff` |
| Validasi hasil #2 | Linter Lockdress: v1 → `LD001`, hasil Tirion → **clean**. Alembic di clone 1M menghasilkan fingerprint **`348e0fe7…`**, identik dengan v2 buatan tangan |
| Rewrite #3/#4 (flash-lite) | 400 (format id model) lalu 403. Berhenti supaya tidak membuang kredit |
| Kebersihan | Tidak ada `~/.tirion`, tidak ada direktori baru di HOME palsu, workspace hanya berisi 1 file `M` |

Status: **PARSIAL**. Jalur headless aman dan hasil edit benar, tetapi tidak ada satu run pun yang `completed` dari awal sampai akhir. Vertex project berubah ke 403 setelah beberapa request, pola yang sama dengan F-V1 kemarin.

### 3b · Omega 1.5.0 (`rehearsal/omega.gated.workflow.json`, provider mock lokal `127.0.0.1:18931`)
| Uji | Hasil |
|---|---|
| Workflow 2 node agent tanpa checkpoint, `kill -9` saat langkah 2 | Run-store sqlite **0 baris**: `workflow run` CLI baru menulis run saat selesai, jadi **tidak ada yang bisa di-resume** (`notes/raw/g3-omega-cli-norunstore.txt`) |
| Pola dengan gate: `step1 → approval → step2` | Run tersimpan `waiting` setelah langkah 1 (request step1 = 1) |
| `workflow approve` lalu `kill -9` saat langkah 2 | Proses mati tanpa child. Run tetap `waiting` dengan **claim basi** |
| `workflow resume --checkpoint latest --release-claim` | "Released the claim …", lalu run kembali `waiting` di gate |
| Approve ulang | `succeeded`, output `SLOW-DONE`. **step1 = 1 request (tidak diulang)**, step2 = 2 (langkah yang sedang jalan diulang, sesuai docs). **Proses yatim: 0**. Tidak ada `~/.omega` |
| Catatan | Tanpa `--provider … --provider-id <model spec>`, `approve`/`resume` memakai provider `echo`, lalu langkah 2 gagal dan approval **terpakai** (run `failed`). `--approver` dengan nama lain ditolak (`approver_not_cli_identity`) |

## Risiko & rekomendasi untuk Day 1 Build

1. **Jebakan `IF NOT EXISTS` + index invalid** adalah inti nilai Lockdress: retry naif melaporkan sukses (rc 0, version di-stamp) padahal index invalid. Preflight wajib menjalankan `SELECT … FROM pg_index WHERE NOT indisvalid` sebelum dan sesudah setiap migration, dan menolak stamp kalau masih ada yang invalid.
2. **`kill -9` client ≠ backend mati.** Backend CIC yang yatim bisa terus jalan dan menyelesaikan index sementara `alembic_version` kosong. Rehearsal harus mencakup dua mode: dengan `client_connection_check_interval` (invalid) dan tanpa (yatim + version tak sinkron). Sesudah crash, cek juga `pg_stat_activity` untuk backend CIC yang masih hidup.
3. **CIC lebih lambat** (3,5–4,3 s vs 2,3–2,8 s) dan menunggu transaksi writer yang lama. Laporan harus menampilkan trade-off ini, bukan hanya "blocking 0".
4. **Sonar**: hanya 1 dari 3 smell sengaja yang terdeteksi (S1764). Untuk demo, pakai rule yang pasti aktif di "Sonar way core", dan jangan mengandalkan S2077/S1481. Job CI hijau walau QG merah, jadi pakai check-run Sonar atau poll `api/qualitygates/project_status?pullRequest=N` (atau `sonar.qualitygate.wait=true`). Proyek harus dibuat lewat import (binding), dan endpoint yang dipakai bersifat **internal** (bisa berubah). QG pada analisis pertama `main` = NONE.
5. **Model**: Vertex project `xmas-517716` tidak andal (403 billing setelah beberapa request). Day 1 butuh provider cadangan yang jelas sebelum ada demo Tirion end-to-end. Jangan pakai provider `claude_code` yang terdeteksi otomatis (F-T4).
6. **Omega**: hanya pakai pola checkpoint-gate (`approval`) dan selalu kirim flag provider ke `run`/`approve`/`resume`. Langkah yang sedang jalan **pasti diulang**, jadi langkah 2 harus idempoten (DB clone baru per langkah).
7. **Infra lokal**: disk VPS sisa ~4,5 GB, jadi batasi rehearsal ke clone 1M dan drop setelah dipakai. Postgres jalan lewat `unshare`. Ini trik VPS, bukan setup produk. Untuk juri, sediakan jalur Docker.
8. Langkah berikut: satukan `load_test.sh` + `crash_*.sh` + `recover.sh` + `fingerprint.sql` menjadi satu CLI `lockdress rehearse <alembic dir>` yang mengeluarkan laporan JSON + Markdown, lalu posting ringkasannya ke PR di samping check Sonar.
