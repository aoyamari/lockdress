# Lockdress — Day 1 Build report

Tanggal: 19 Des 2026, 05:00–06:10 UTC. VPS yang sama dengan spike: PostgreSQL 16.16 (extract lokal, port 55432,
`scripts/pg.sh`), Python 3.14 (venv) / 3.12 (CI), Alembic 1.20.1, psycopg 3.3.10, Tirion 0.5.0.983,
`@future-agi/omega-core` 1.5.0. Semua angka di bawah berasal dari run nyata; bukti mentah ada di `notes/raw/day1/`.

## Ringkasan

| # | Target | Status | Inti |
|---|---|---|---|
| 1 | Gate 3a Tirion → DeepSeek | **BLOCKED (key)** | Jalur headless sudah tersambung ke `api.deepseek.com/v1`, tapi server menjawab **401 "api key … is invalid"**. Tidak ada rewrite Tirion yang `success` |
| 2 | Corpus 10–12 migration | **DONE** | 12 migration: 6 `rewrite` (index ×2, constraint ×2, SET NOT NULL ×2), 3 `needs-human`, 3 `safe` (termasuk 1 false positive statis) |
| 3 | Template + seeder + guard | **DONE** | `lockdress_tpl_100k` (25 MB, 1,7 s) dan `lockdress_tpl_1m` (135 MB, 9,2 s); clone FILE_COPY 0,3–0,75 s, drop 0,07 s; guard < 1,5 GB |
| 4 | Rehearser + sampler + verifier dua clone | **DONE** | 3 profil × 1M baris. Semua rewrite referensi identik 0 diff (skema + data). Blocking turun di bawah ambang di 17/18 sel; 1 sel gagal tipis (lihat §4) |
| 5 | Crash matrix 3 jalur + invalid index | **DONE** | client-kill (dengan/tanpa check interval), postmaster immediate + WAL replay, kill saat `CREATE DATABASE … TEMPLATE`. Jebakan `IF NOT EXISTS` terbukti dan dipulihkan |
| 6 | Omega durable + `make plug-test` | **PASS** | kill -9 di tengah langkah `load`: 0 langkah selesai diulang, 0 proses/clone/backend yatim, hasil = run referensi |
| 7 | Test, coverage, secret scan, commit, push | **DONE** | pytest 35/35 (unit + integrasi PG, juga di CI), coverage 95%, npm 5/5, secret scan 0 hit, push `main` → **QG OK** |

## 1. Gate 3a — Tirion headless → DeepSeek (BLOCKED)

- Konfigurasi (`tirion-home/config/user-settings.toml`, gitignored): profil `openai_compatible` dengan
  `base_url = "https://api.deepseek.com/v1"`, `wire_api = "chat"` (karena default-nya Responses API, F-T7), dan kredensial
  `primary = { source = "environment", name = "DEEPSEEK_API_KEY" }`. Nilai key tidak pernah ditulis ke config.
- Runner `scripts/tirion-deepseek.sh <slug> [model]`: `env -i` hanya berisi PATH, HOME palsu, `TIRION_HOME`, LANG, dan
  `DEEPSEEK_API_KEY` (di-source dari `~/.config/night-shift/deepseek.env`, tidak dicetak). Tidak ada
  `GITHUB_TOKEN`/`SONAR_TOKEN`. Flag: `--build-provider-profile openai_compatible --access workspace
  --prompt-permission-mode fail-on-ask --shell-sandbox required --no-subagents --timeout 300 --max-model-requests 12
  --format jsonl -p …`. (`--no-app` adalah opsi installer, sedangkan binary dipakai dari `~/night-shift-stage0/bin`.)
- Hasil: `GET /v1/models` lewat curl → `authentication_error`. Run Tirion → event `failed`:
  `OpenAI-compatible (custom) 401 Unauthorized: Authentication Fails, Your api key: **** is invalid`, `run_outcome=failed`,
  3,1 s, tanpa biaya. Bukti: `notes/raw/day1/gate3a-tirion-deepseek-401.jsonl` (sudah di-mask).
- Diagnosis tanpa membuka nilai: isi file hanya 1 baris `DEEPSEEK_API_KEY=` dengan nilai 36 karakter, tanpa awalan `sk-`,
  tanpa kutip atau CR. Key DeepSeek platform biasanya `sk-` + 32 karakter, jadi kemungkinan besar ini bukan key
  platform DeepSeek (atau key-nya sudah dicabut). Aku tidak mencoba-coba endpoint lain dengan key itu.
- Nama model belum bisa dicek karena `/v1/models` juga 401. Default runner `deepseek-chat`; `deepseek-flash` bisa dipakai
  lewat argumen kedua setelah key valid.
- Cek kebocoran: nilai key tidak ada di file mana pun di repo/runs (dibandingkan byte-per-byte, tanpa dicetak).
- **Konsekuensi jujur**: semua file `reference_rewrite.py` adalah **buatan tangan**, bukan output model. Verifier, crash
  matrix, dan pipeline Omega sudah siap menerima `tirion_rewrite.py`
  (`lockdress corpus --rewrites tirion`), tetapi belum ada satu pun rewrite Tirion yang lolos di Day 1.

## 2. Corpus (`corpus/cNN_*`)

| slug | label | pola | lint |
|---|---|---|---|
| c01_index_plain | rewrite | `op.create_index` | LD001 |
| c02_unique_index_sql | rewrite | raw `CREATE UNIQUE INDEX` | LD001 |
| c03_fk_validate | rewrite | `op.create_foreign_key` tanpa NOT VALID | LD003 |
| c04_check_validate | rewrite | `op.create_check_constraint` | LD003 |
| c05_set_not_null | rewrite | `alter_column(nullable=False)` | LD004 |
| c06_set_not_null_sql | rewrite | raw `SET NOT NULL` | LD004 |
| c07_alter_type | needs-human | int → bigint | LD005 |
| c08_volatile_default | needs-human | `DEFAULT gen_random_uuid()` | LD006 |
| c09_backfill_update | needs-human | `UPDATE` semua baris dalam satu transaksi | LD007 |
| c10_safe_cic | safe | sudah CONCURRENTLY di `autocommit_block` | – |
| c11_safe_nullable_column | safe | kolom nullable tanpa default | – |
| c12_safe_index_new_table | safe | index biasa di tabel yang dibuat di migration yang sama | LD001 (**false positive statis**, kandidat baseline squawk) |

Lint statis sekarang punya LD001–LD007, hanya memeriksa `upgrade()`, dan mengklasifikasikan `rewrite` /
`needs-human` / `safe`. Untuk 11/12 entri, kelas statis cocok dengan label; c12 sengaja jadi false positive. Entri
`needs-human` tidak pernah dikirim ke rewrite.

## 3. Template, clone, guard

- `rehearsal/seed_v2.sql`: `customers` 50k baris + `orders` N baris via `generate_series`, lalu `VACUUM ANALYZE`.
  Seeder dibatasi 1M baris (konstanta `MAX_ROWS`).
- Server: `archive_mode=off`, `wal_level=minimal`, `max_wal_senders=0`, `max_wal_size=256MB`, `min_wal_size=64MB`, `jit=off`.
- Clone: `CREATE DATABASE … TEMPLATE … STRATEGY = FILE_COPY` (copy tanpa WAL), nama wajib berawalan `ld_`/`ldtest_`/`ldplug_`
  (template tidak bisa ditimpa). Drop: `DROP DATABASE … WITH (FORCE)` di `finally` setiap trial.
- Guard: `guard.check()` dipanggil sebelum setiap clone/seed. Kalau free disk < 1,5 GB (`LOCKDRESS_MIN_FREE_GB`), semua
  clone di-drop dan run berhenti (`DiskLow`, CLI exit 4). Diuji di integration test dengan floor buatan.
- Disk akhir sesi: 12 GB bebas, 0 clone tersisa. Template lama `tpl_100k`/`tpl_1m` dari spike masih ada (dipakai skrip spike).

## 4. Rehearser + verifier (1M baris, 8 klien pgbench)

Profil: `oltp` (pgbench SELECT/UPDATE orders + UPDATE customers), `longread` (+1 query memegang ACCESS SHARE 4 s),
`idle` (+1 sesi idle-in-transaction 4 s). Sampler 100 ms hanya menghitung backend traffic; wait milik migration dicatat
terpisah. Nilai ditampilkan sebagai `blocked ms` traffic per profil (oltp / longread / idle), budget 500 ms.

| migration | asli | rewrite (referensi) | verifier 2 clone |
|---|---|---|---|
| c01 index | 7.600 / 7.200 / 12.000 | 0 / 0 / 0 | identik, 0 diff |
| c02 unique index | 800 / 1.600 / 800 | 0 / 0 / 0 | identik |
| c03 FK | 4.800 / 4.800 / 4.100 | 0 / 0 / 0 | identik |
| c04 CHECK | 1.600 / 21.600 / 20.000 | 0 / 0 / 0 | identik |
| c05 SET NOT NULL | 3.100 / 21.600 / 20.800 | 0 / 0 / 0 | identik |
| c06 SET NOT NULL (SQL) | 0 / 18.400 / 16.800 | 0 / 0 / **800** | identik |
| c07 ALTER TYPE | 12.800 / 30.400 / 32.800 (orders di-rewrite, relfilenode berubah) | – needs-human | – |
| c08 volatile default | 37.600 / 53.600 / 55.200 (orders di-rewrite) | – needs-human | – |
| c09 backfill | 61.600 / 60.500 / 60.900 | – needs-human | – |
| c10 safe CIC | 0 / 0 / 0 | – | – |
| c11 nullable column | 0 / **16.800 / 16.800** | – | – |
| c12 index tabel baru | 0 / 0 / 0 | – | – |

Temuan:
1. **Rewrite "buku teks" tidak cukup.** Pada run pertama (`notes/raw/day1/corpus-v1-textbook-rewrites.md`), rewrite
   NOT VALID/VALIDATE dan SET NOT NULL via CHECK bernilai 0 di `oltp`, tapi **19.200–37.500 ms** di `longread`/`idle`.
   Penyebabnya: `ADD CONSTRAINT … NOT VALID`, `SET NOT NULL`, dan `DROP CONSTRAINT` tetap butuh ACCESS EXCLUSIVE sesaat,
   mengantre di belakang transaksi panjang, dan seluruh traffic ikut mengantre di belakangnya. Perbaikannya, helper
   `_ddl()`: tunggu tanpa lock (poll `pg_locks` + `pg_stat_activity`) sampai tidak ada transaksi lama yang memegang
   tabel, lalu `lock_timeout = 100ms` + retry. CIC sengaja tidak diberi `lock_timeout` karena akan meninggalkan index
   invalid. Setelah itu c03–c06 menjadi 0–300 ms (`corpus-v2-…md`) dan 0 di run final kecuali satu sel.
2. **Satu sel gagal tipis: c06 rewrite / `idle` = 800 ms > 500.** Root cause dari `locks.jsonl`: **satu sampel** menangkap
   8 query yang masing-masing menunggu ≤ 25 ms (`SET NOT NULL` menunggu transaksi pgbench yang pendek). Metrik
   `blocked_ms` = jumlah waiter × 100 ms membesarkan blip itu menjadi 800 ms. Total wait yang teramati per query
   = 193,8 ms (aslinya 16.661 ms). Kriteria tidak kuubah setelah melihat hasil: corpus tetap **11/12** menurut kriteria
   awal. Metrik pelengkap `blocked_ms_observed` sudah ditambahkan untuk run berikutnya. Hasil ini juga bervariasi antar
   run (c03/idle 300 ms di v2, 0 di final; c06/idle 0 di v2, 800 di final).
3. **Migration "aman" pun bisa memblokir.** c11 (kolom nullable, perubahan katalog saja) memblokir 16.800 ms di
   `longread`/`idle` karena ACCESS EXCLUSIVE-nya mengantre. Linter statis tidak akan pernah melihat ini; rehearsal bisa.
4. **False positive statis terbukti aman.** c12 di-flag LD001, tapi rehearsal menunjukkan 0 ms di ketiga profil.
5. **p99 tidak sensitif** karena hanya 8 dari ±20–60 ribu transaksi yang tertahan (<1%). Max latency dan max wait jauh
   lebih informatif (c08: max latency 6.877 ms dengan p99 8,3 ms). Laporan menampilkan keduanya.
6. **Trade-off kecepatan**: rewrite CIC lebih lambat (c01: 4,1 s → 5,7 s), tapi 0 query tertahan.

## 5. Crash matrix (v2_cic, 1M baris; `notes/raw/day1/crash-*.md`)

| jalur | fase saat crash | sesudah crash | retry naif (`IF NOT EXISTS`) | recovery Lockdress |
|---|---|---|---|---|
| client-kill + `client_connection_check_interval=1s` | waiting for writers before build | backend mati, **index INVALID** | **rc 0, index tetap INVALID** (jebakan terbukti) | DROP INDEX CONCURRENTLY → retry ×2 → converged, fingerprint = clean |
| client-kill tanpa check interval | sama | **backend CIC yatim** tetap jalan (`Lock:virtualxid`), lalu menyelesaikan index; `alembic_version` kosong | – | retry idempoten → converged |
| postmaster `stop -m immediate` | sama | restart + WAL replay ±330 ms (`redo starts/done` tercatat), index INVALID | rc 0, tetap INVALID | converged, fingerprint = clean |
| kill saat `CREATE DATABASE … TEMPLATE` | copy FILE_COPY | client-kill: DB tetap jadi (backend menyelesaikan). Postmaster-kill: DB tidak ada di katalog, tapi **direktori `base/<oid>` yatim tertinggal** (1,4–3,1 MB) | – | yatim di-reclaim (hanya server lokal, hanya OID tanpa baris `pg_database` yang dibuat sesudah percobaan dimulai), clone ulang identik dengan template |

Rewrite c01 menangani jebakan sendiri: sebelum CIC, ia mengecek `pg_index.indisvalid` lalu men-drop sisa yang invalid.
Perintah `lockdress preflight --db X` mengembalikan exit 3 selama ada index invalid (tolak upgrade/stamp).

## 6. Omega durable orchestrator + `make plug-test` (`notes/raw/day1/plug-test.json`)

- `orchestrator/pipeline.mjs`: setiap langkah (`lint → load → correct → report`) per trial adalah `toolStep` omega-core
  yang menjalankan `python -m lockdress_py.trial step`. Checkpoint pakai `createWorkflowCheckpointer({ store:
  new FileWorkflowRunStore(...), durability: "sync" })` dengan `threadId` per nama run.
- Ledger `lockdress_py/ledger.py`: JSONL append + flush + `fsync`, kunci `(migration, scale, profile, step)`. Langkah
  yang sudah `done` dikembalikan dari ledger dan tidak dikerjakan ulang. Baris terpotong karena kill -9 ditutup dulu
  sebelum append berikutnya (bug ini ditemukan oleh unit test dan sudah diperbaiki).
- Proses langkah memakai `PR_SET_PDEATHSIG`, jadi ikut mati bersama orchestrator. Setiap start menjalankan sweep yang
  men-drop clone `ldplug_*` yatim.
- **Temuan vs Gate 3b**: lewat **SDK** (bukan CLI `omega workflow run`), checkpoint per langkah sudah cukup untuk resume
  tanpa approval gate. Probe dengan kill -9 di tengah s2 menunjukkan s1 tidak diulang dan s2 diulang. Lewat CLI dulu
  tidak ada record sama sekali sampai run selesai.
- Hasil `make plug-test` (c01 + c03, 100k, oltp; total 54 s):
  - kill -9 mendarat di `c03_fk_validate|100k|oltp|load` (pgbench + alembic + sampler hidup)
  - setelah kill: proses yatim **0** dalam 1,5 s; clone yatim `ldplug_c03_fk_validate_oltp` (di-drop oleh sweep saat restart)
  - langkah selesai yang diulang: **0**; diulang karena terputus: hanya langkah `load` yang terbunuh
  - clone/proses/backend yatim di akhir: **0 / 0 / 0**; 8/8 key `done`; ringkasan stabil **identik** dengan run referensi

## 7. Test, coverage, CI, secret scan

- pytest **35/35** (lokal ±80 s, CI ±45 s): unit (report, lint LD001–LD007, guard, ledger, CLI, corpus) + integrasi PG (seed, guard,
  load_run 2 profil, verifier, rehearse + 4 jalur crash, preflight, corpus, langkah trial + audit). Coverage Python
  **95%** (±1.140 statement). npm typecheck + 5/5 test.
- CI (`.github/workflows/sonar.yml`): PG16 bawaan runner Ubuntu 24.04 dijalankan lewat `pg_ctl` di port 55432 (jadi test
  crash postmaster juga jalan di CI), lalu pytest dengan coverage dan Sonar scan dengan `sonar.qualitygate.wait=true`.
  `scripts/pg.sh` sekarang membaca `LOCKDRESS_PG_BIN`/`PGDATA` dan hanya memakai `unshare` saat root.
- `sonar.sources` tetap `src,lockdress_py`. `orchestrator/pipeline.mjs` dan `scripts/` tidak masuk analisis Sonar;
  pipeline diuji lewat `make plug-test`, bukan unit test.
- `scripts/secret_scan.sh`: pola token umum di working tree (termasuk untracked) dan seluruh history git, plus nilai
  literal key dari `sonar.env`/`deepseek.env` (dibandingkan tanpa dicetak) → **0 hit**.
- **Push**: `main` di-push fast-forward dari `337acca` sampai `f0cbd8f` (tanpa force/rewrite). PR #1 tetap OPEN, tidak di-merge.
- **Quality Gate `main` = OK** di `f0cbd8f` (CI sukses, scan menunggu QG): reliability A, **security A**, maintainability A,
  coverage kode baru **95,5%**, duplikasi 0,0%, hotspot reviewed 100%, **0 isu baru**.
- Jalan ke sana jujur, tidak ada isu yang ditandai "accepted". Push pertama QG **ERROR** (security E, 7 isu); semuanya
  diperbaiki di kode:
  - S8705 adalah **bug nyata**: child `CREATE DATABASE` di crash matrix menyisipkan nama template dari CLI ke string
    `python -c` (code injection). Sekarang kodenya konstan, nama dikirim lewat argv dan di-quote dengan `sql.Identifier`.
  - S2115: cluster rehearsal (lokal dan CI) sekarang memakai **scram-sha-256**, bukan `trust`. Password lokal ada di
    `~/.config/lockdress/pg.env` (600, tidak pernah dicetak); CI memakai password acak per run yang di-mask. Kode
    menolak jalan tanpa password (`NoPassword`).
  - S8707: semua path dari CLI lewat `paths.safe_path` (realpath di bawah cwd/tempdir/`LOCKDRESS_WORKDIR`); nama DB
    lewat `paths.safe_ident`; `--pg-ctl` harus executable yang ada.
  - S4790: fingerprint sisi Python memakai sha256 (field diganti nama `schema_sha`/`data_sha`).
- Satu test integrasi sempat gagal di CI karena asumsinya bergantung kecepatan mesin (`v1_plain` 100k di bawah budget
  di runner GitHub). Test itu diganti kasus deterministik (c04 di bawah `longread`).

## Masalah terbuka / Day 2

1. **Gate 3a**: butuh DeepSeek API key yang valid (key platform `sk-…`), lalu jalankan
   `scripts/tirion-deepseek.sh c01_index_plain` → `lockdress corpus --rewrites tirion --only c01_index_plain`.
2. Ganti kriteria lulus utama ke wait per query (`blocked_ms_observed` + max wait) dan ulangi tiap sel ≥3× untuk
   melihat variansnya.
3. Jalur Docker untuk juri; posting ringkasan rehearsal ke PR di samping check Sonar.
4. Baseline squawk untuk c12 dan c11.
