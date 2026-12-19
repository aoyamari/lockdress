# Lockdress — Day 2 Build report

Tanggal: 19 Des 2026, ±06:40–09:30 UTC. VPS yang sama: PostgreSQL 16.16 (port 55432, scram), Python 3.14 (venv) /
3.12 (CI), Tirion 0.5.0.983, `@future-agi/omega-core` 1.5.0, squawk 2.75.0. Semua angka berasal dari run nyata.
Bukti mentah: `notes/raw/day2/`. Commit Day 2: `1052d9c`, `9166668`, `68a61bd`, `5b49c53`, `3f301a6` (+ laporan ini).

## Ringkasan

| # | Target | Status | Inti |
|---|---|---|---|
| 1 | Gate 3a: Tirion headless → Surplus Intelligence | **DONE** | `deepseek-v4.1-flash-1214`, 6/6 run `completed`, 6/6 rewrite (index ×2, constraint ×2, SET NOT NULL ×2) lolos verifier 2 clone (0 diff) dan 0–27 ms wait di 9/9 run per entri @1M. Biaya total $0,058 |
| 2 | Metrik wait per query + baseline squawk | **DONE** | Kriteria baru (≤ 500 ms observed, ≤ 250 ms per query), sampler 50 ms, `--repeat 3`. Corpus referensi **12/12** (Day 1: 11/12; c06 sekarang 0–4 ms). squawk luput di c09 dan c11 |
| 3 | Publisher + rekonsiliasi + Active Sonar Fix Lane | **DONE** (lihat catatan jujur) | 4 PR nyata (#2–#5). kill -9 setelah push di GitHub nyata → tetap 1 PR, tanpa push kedua. Fix lane: PR #5 merah → Tirion → re-verify → push → **hijau** dalam 1 putaran. PR #5 adalah **drill dengan cacat yang sengaja disisipkan**, karena 3 PR Tirion asli langsung hijau |
| 4 | Morning report jujur dari ledger | **DONE** | `runs/2026-12-19/morning-report.md` (salinan: `notes/raw/day2/morning-report-2026-12-19.md`), deterministik, bagian pertama "What went wrong overnight" |
| 5 | Dry run, jalur juri, QG `main` | **DONE** | Dry run 17,7 menit dengan kill -9 + resume: 0 langkah diulang, 0 yatim. Kalibrasi: **46 iterasi** ≈ 6,45 jam kerja. `scripts/judge-run.sh` PASS di cluster baru. Dockerfile ditulis tapi **belum di-build** (VPS tanpa docker). Test 63/63, coverage 93%, secret scan 0, QG `main` OK |

## 1. Gate 3a — Tirion headless → Surplus Intelligence

- `tirion-home/config/user-settings.toml` (gitignored): `base_url = "https://api.surplusintelligence.ai/v1"`, `wire_api = "chat"`,
  kredensial tetap `source = "environment", name = "DEEPSEEK_API_KEY"`. File secret tidak diubah dan nilainya tidak pernah dicetak.
- `GET /v1/models` → HTTP 200, 595 model. Pilihanku **`deepseek-v4.1-flash-1214`** (snapshot 14 Des: `tools`,
  `tool_choice`, `parallel_tool_calls`, `structured_outputs`; lebih murah dari `deepseek-v4.1-flash`: $0,105/$0,55 per 1M token).
  Jadi default di `scripts/tirion-deepseek.sh` dan `scripts/tirion-fix.sh`.
- Catatan: Tirion tidak punya status `success`. Status sukses di event `run_outcome` adalah **`completed`**, dan itu yang dicek.
  Tirion juga memberi peringatan bahwa profil custom melewati URL allow-list. Ini wajar karena base_url-nya sengaja kita set.
- Hasil (`notes/raw/day2/tirion-runs.json`): semua run memakai tool nyata (`read_slice`, `apply_patch`).

| slug | pola | outcome | detik | token in/out | biaya |
|---|---|---|---|---|---|
| c01_index_plain | CREATE INDEX | completed | 45 | 56k / 5,8k | $0,0057 |
| c02_unique_index_sql | CREATE UNIQUE INDEX (SQL) | completed | 47 | 33k / 6,9k | $0,0044 |
| c03_fk_validate | ADD CONSTRAINT FK | completed | 61 | 33k / 11k | $0,0069 |
| c04_check_validate | ADD CONSTRAINT CHECK | completed | 99 | 47k / 23k | $0,0158 |
| c05_set_not_null | SET NOT NULL (alter_column) | completed | 43 | 33k / 12k | $0,0079 |
| c06_set_not_null_sql | SET NOT NULL (SQL) | completed | 92 | 33k / 27k | $0,0171 |

- Corpus `--rewrites tirion --repeat 3` @1M, 3 profil (`notes/raw/day2/corpus-tirion-1m-x3.md`): **6/6 ok**, 2-clone verify
  identik (0 diff skema/data) untuk semuanya. Rewrite: observed wait 0 ms di semua run kecuali c05/idle (maks 26,6 ms, wait
  terlama 10,4 ms) dan c06/longread (2 ms). Aslinya 0,3–22 detik.
- Rewrite c01 dari Tirion menangani jebakan `IF NOT EXISTS` sendiri (cek `indisvalid`, lalu `DROP INDEX CONCURRENTLY`).
  Crash rehearsal client-check + postmaster: setelah crash, retry naif rewrite ini **tidak** meninggalkan index invalid
  (beda dengan rewrite naif di Day 1). Recovery converged, fingerprint sama dengan run bersih.

## 2. Metrik wait per query + baseline squawk

**Kriteria baru (ditetapkan sebelum run Day 2, tidak diubah sesudahnya):** sebuah run lulus kalau rc 0, tidak ada index
invalid, `blocked_ms_observed` ≤ 500 ms (jumlah wait terlama yang teramati untuk tiap query traffic yang tertahan) **dan**
`max_wait_ms` ≤ 250 ms (tidak ada satu query pun yang menunggu lebih lama; alasan: rewrite memakai `lock_timeout 100ms`,
jadi ruangnya ±2 percobaan). Sebuah sel lulus hanya kalau **semua** ulangannya lulus (yang menentukan adalah run terburuk).
Sampler dipercepat 100 → 50 ms. Metrik kasar Day 1 (`waiters × interval`) tetap ditampilkan, ditambah `blocked_ms_bound`
(batas atas: + 1 interval per query).

Corpus referensi `--repeat 3` @1M (`notes/raw/day2/corpus-reference-1m-x3.md`): **12/12 entri ok**.

- **c06 / idle**: kasus Day 1 (kasar 800 ms dari satu sampel 8 waiter × ≤ 25 ms). Sekarang observed 0 / 0 / 0,9 ms
  dalam 3 run, wait terlama 0,9 ms. Jadi lulus karena diukur lebih akurat, bukan karena ambangnya dilonggarkan. Unit test
  `test_wait_criterion_replaces_sample_count` mengunci kasus ini, termasuk arah sebaliknya: satu wait 300 ms tetap gagal
  meskipun totalnya kecil.
- **Varians kini terlihat.** Contoh c02 asli: 305–2.268 ms antar run. Sebagian run asli c02 bahkan "lulus" (oltp 442 ms,
  wait 56 ms) sementara yang lain gagal. Index unik yang pendek memang berada di batas ambang, dan ini baru tampak karena
  tiap sel diulang.
- Kriteria baru tidak melunakkan kasus yang benar-benar buruk: semua sel asli c01, c03–c05 dan c07–c09 tetap ✗ (wait per
  query 0,15–12 detik).

**squawk 2.75.0** (`scripts/get-squawk.sh`, sha256 dipin; rilis upstream tidak menerbitkan checksum, jadi sha dicatat saat
unduhan pertama): SQL dari `alembic upgrade head --sql` (offline). Pembukuan `alembic_version` dibuang karena memicu
`prefer-text-field` palsu. Aturan generik (`require-lock-timeout`, `require-statement-timeout`, `prefer-text-field`, …)
dipisahkan dari aturan lock.

| migration | squawk (aturan lock) | rehearsal | perbandingan |
|---|---|---|---|
| c01–c06 | require-concurrent-index-creation / constraint-missing-not-valid / adding-foreign-key-constraint / adding-not-nullable-field | tertahan | sepakat |
| c07 ALTER TYPE | changing-column-type | 12–32 detik | sepakat |
| c08 volatile default | adding-field-with-default | 35–97 detik | sepakat |
| **c09 backfill UPDATE** | **bersih** | **60–69 detik** | **squawk luput**: UPDATE seluruh tabel tidak punya aturan lock |
| c10 CIC | bersih | 0 | sepakat |
| **c11 kolom nullable** | **bersih** (hanya generik `require-lock-timeout`) | **17–19 detik** di longread/idle | **squawk luput** di aturan lock. Saran generiknya kebetulan memang obatnya, tapi saran yang sama juga muncul di c10, di mana justru salah untuk CIC |
| c12 index tabel baru | bersih | 0 | sepakat. Yang false positive justru lint **Lockdress** (LD001); squawk tahu tabelnya dibuat di file yang sama |

## 3. Publisher, rekonsiliasi remote, Active Sonar Fix Lane

**Publisher** (`lockdress_py/publisher.py`, `lockdress publish`):
- Branch `lockdress/<slug>-<base sha 7>`. Replay key = sha256(slug, base sha, bytes asli, bytes rewrite)[:16], ditulis sebagai
  trailer `Replay-Key:` di commit dan di body PR. Author/committer dan tanggalnya dipin ke commit base, jadi rerun
  menghasilkan **sha commit yang sama**.
- Sebelum push atau membuka PR: `git ls-remote` + daftar PR terbuka yang membawa trailer. Kalau PR-nya sudah ada → dipakai
  ulang. Kalau commit deterministik sudah ada di remote (atau jadi leluhur tip, misalnya setelah fix round) → tidak di-push
  lagi. Kalau isi remote asing → `needs-human`. Tidak pernah force push. Kalau ada >1 PR dengan key yang sama → error duplikat.
- Hanya entri `rewritten+verified` dengan `ok` yang bisa dipublish. Body PR berisi tabel bukti sebelum/sesudah (mode lock,
  observed/max wait per profil, metrik kasar, rc, diff 2 clone, sha skema, hasil crash, squawk), semuanya dari JSON entri.

**Uji nyata di `aoyamari/lockdress`** (base `5b49c53`, target `examples/target_app/versions/*.py`):

| PR | isi | jalur | gate (check-run di head SHA) |
|---|---|---|---|
| #2 | rewrite Tirion c01 (CREATE INDEX) | created, rerun → `reused-pr` (sha commit sama `cb8574b`) | **pass** `cb8574bc4695` |
| #3 | rewrite Tirion c03 (ADD CONSTRAINT FK) | **kill -9 setelah push** (`LOCKDRESS_PUBLISH_CRASH_AT=after_push`, rc 137): branch ada, PR belum. Rerun → `created-pr` #3 **tanpa push kedua**. Run ketiga → `reused-pr` | **pass** `3b5d7d1ff53c` |
| #4 | rewrite Tirion c05 (SET NOT NULL) | created | **pass** `c7cc5fc27f9d` |
| #5 | **drill fix lane**: rewrite Tirion c01 + **1 cacat yang sengaja disisipkan** (`is_valid is False or is_valid is False`, python:S1764) | created, diberi komentar penjelasan di PR | **fail** `52a57f15` → fix → **pass** `6a3ff591` |

Ledger publisher: 4× `pushed` untuk 4 PR (tidak ada push ganda). Unit test mencakup kill -9 nyata (proses anak dibunuh
`SIGKILL`) di `after_push` dan `after_pr`, isi branch asing, dan PR duplikat.

**Active Sonar Fix Lane** (`lockdress_py/sonar_lane.py`, `lockdress sonar-lane`):
- Gate dibaca dari check-run **`SonarCloud Code Analysis`** (app `sonarqubecloud`) pada head SHA PR. Fail-closed: belum ada /
  belum completed / neutral / cancelled / timed_out / analisis Sonar untuk SHA lain (`api/project_pull_requests/list`)
  = tidak lulus, dan timeout = gagal. Status job CI **tidak** dibaca. Bukti kenapa: di PR #1, `test-and-scan` = success
  sementara check-run Sonar = failure.
- Issue diambil dari `api/issues/search?pullRequest=N` + `api/hotspots/search?pullRequest=N` (token lewat `scripts/sq.sh`,
  tidak pernah masuk argv atau log). Temuan di luar file target → `needs-human`, tidak dikirim ke Tirion.
- Patch dari Tirion **wajib** lolos verifier Lockdress sebelum di-push: lint `safe`, 2 clone identik dengan migration asli,
  dan load run 3 profil di dalam kriteria. Push hanya fast-forward. Maks 2 putaran, sesudah itu `needs-human`.
- PR #5 (`notes/raw/day2/sonar-lane-pr5.json`): putaran 0 gate **fail** (1 BUG S1764) → prompt berisi issue → Tirion
  `completed` ($0,0013), diff-nya tepat menghapus sub-ekspresi duplikat → verifier: static safe, identik 0/0, observed 0 ms
  di oltp/longread/idle @1M → push `6a3ff59` (trailer `Sonar-Fix-Round: 1`, `Replay-Key`) → check-run head baru:
  **Quality Gate passed**.

**Catatan jujur target 3:** kode yang ditulis Tirion untuk 3 pola (c01, c03, c05) sudah bersih menurut Sonar (0 issue,
0 hotspot), jadi tidak ada PR "asli" yang merah. Untuk membuktikan alur merah → hijau, aku membuat PR #5 sebagai drill
yang terang-terangan: satu cacat nyata yang terdeteksi Sonar disisipkan dengan sengaja (perilakunya tidak berubah;
Lockdress sendiri tidak bisa melihat cacat ini, dan itulah gunanya Sonar). Gate, issue, perbaikan Tirion, verifikasi, dan
gate hijaunya semua nyata. PR #2–#5 dibiarkan open (tidak di-merge), PR #1 tidak disentuh.

Sonar di `main` sendiri juga sempat merah setelah push pertama Day 2 (`68a61bd`): `pythonsecurity:S8705` (argumen git dari
CLI di `publisher.make_plan`) dan `python:S3516` (`night.main` selalu return 0). Keduanya diperbaiki di kode (`5b49c53`:
nama objek lewat stdin `git cat-file --batch`, ref/repo/sha/project divalidasi, `--end-of-options`), tidak di-"accept".

## 4. Morning report (`lockdress_py/morning.py`)

- Murni dari record ledger: tanpa DB, tanpa jam, tanpa model. Ledger yang sama selalu menghasilkan Markdown yang sama
  (ada test-nya).
- Urutan: **What went wrong overnight** (langkah terputus dan dipulihkan / masih terbuka, crash publisher yang dipulihkan,
  `needs-human`, sel yang ditolak verifier beserta angkanya, migration "safe" yang memblokir, titik buta squawk, crash
  recovery yang gagal, Sonar lane `needs-human`) → tabel per migration (`safe` / `rewritten+verified` / `needs-human` /
  `rejected` / `safe (blocked under load)`, rentang before/after observed + max wait dari semua run semua iterasi, verify,
  squawk) → crash recovery → PR dan gate Sonar per head SHA, dikelompokkan per PR lewat Replay-Key.
- `runs/2026-12-19/morning-report.md` = ledger dry run 2 + ledger PR. Bagian pertamanya mencatat: kill -9 di c03
  iterasi 2 (dipulihkan), crash publisher c03 setelah push (dipulihkan), 3 `needs-human`, c11 memblokir 17–18 detik di 2
  iterasi, dan squawk luput di c09/c11.

## 5. Dry run, kalibrasi, jalur juri, quality gate

**Overnight orchestrator** `orchestrator/night.mjs` (Omega, checkpoint sync): satu langkah Omega per entri × iterasi
(`python -m lockdress_py.night entry`, idempoten lewat ledger), 1 langkah crash (client-check + postmaster pada rewrite c01),
dan langkah terakhir `report`. Prefix clone `ldnight_`, sweep yatim di setiap start. `scripts/night_drill.py`
menjalankannya, membunuh node dengan kill -9 di tengah langkah, mengaudit, lalu resume.

| drill | iterasi | kill -9 di | yatim setelah kill | rerun | langkah selesai yang diulang | yatim akhir | wall |
|---|---|---|---|---|---|---|---|
| `2026-12-19-dry` | 1 | c06 (detik 297) | clone `ldnight_load_longread` (di-drop sweep) | rc 0 | 0 | 0 clone, 1 "proses"* | 9,2 mnt |
| `2026-12-19-dry2` | 2 | c03 iterasi 2 (detik 650) | clone `ldnight_load_longread` (di-drop sweep) | rc 0 | **0** | **0 / 0** | **17,7 mnt** |

\* Yang terdeteksi sebagai "proses yatim" di drill 1 adalah server Postgres itu sendiri: crash rehearsal postmaster
me-restart server dari dalam langkah, sehingga server mewarisi penanda `LOCKDRESS_PLUG=1`. Sudah diperbaiki (`crash._restart`
membuang penanda itu), lalu drill 2 bersih. Omega juga memperingatkan `OMEGA_WORKFLOW_TOOL_JOURNAL_ABSENT` ("tool calls re-run
on resume"). Itu persis alasan ada ledger fsync: hanya langkah yang sedang berjalan saat kill yang diulang.

**Kalibrasi 6,5 jam** (dari `step_seconds` drill 2, 1M baris, 3 profil, 1 run per sel, tanpa Tirion):
- 1 iterasi 12 entri = **504 s** (entri rewrite 50–57 s: 6 load run + 2 clone verify; needs-human/safe 18–40 s), crash 26 s.
- (23.400 − 26) / 504 → **46 iterasi** ≈ 23.219 s = **6,45 jam** kerja nyata:
  `node orchestrator/night.mjs --name 2026-12-20 --iterations 46 --scale 1m` (≈ 3.312 load run + 276 verifikasi 2 clone).
- Tidak ada `sleep` pengisi. Satu-satunya jeda adalah bagian pengukuran itu sendiri: ±2 detik traffic pgbench sebelum
  migration dan 1,5 detik ekor, saat pgbench sedang berjalan.
- **Bug yang ketemu lewat kalibrasi:** `pgbench … -d <db>`. Di pgbench, `-d` artinya `--debug`, bukan nama DB. Setiap load run
  menulis ±10 MB log debug (2 GB hari ini; 46 iterasi ≈ 33 GB, yang akan memicu disk guard di tengah malam). Diperbaiki
  (`3f301a6`). Ukur ulang c01 + c04: 6,9 MB vs ±110 MB, TPS pgbench +15%, angka lock tetap di rentang yang sama
  (`notes/raw/day2/corpus-postfix-pgbench-debug-off.md`). Konsekuensi jujurnya: semua angka corpus Day 1/Day 2 diukur dengan
  overhead debug di sisi klien pgbench. Perbandingan sebelum/sesudah tetap berlaku, tapi TPS absolutnya sedikit lebih rendah.
- Disk setelah perbaikan ≈ 40 MB per iterasi → 46 iterasi ≈ 1,8 GB (bebas sekarang 12 GB, guard 1,5 GB).

**Jalur juri:**
- `scripts/judge-run.sh [plug-test|test|corpus]`: cluster PG16 sekali pakai (scram, password acak di file 0600), venv, npm,
  squawk, template 100k, lalu `make plug-test`. Diuji di VPS ini dari nol di port 55433: **PASS** dalam 54 detik
  (`notes/raw/day2/plug-test-judge-run.json`). Run pertama via skrip ini sempat FAIL karena `stable_summary` membandingkan
  verdict lock-wait (`over_budget`) antara run ref dan run kill, padahal itu timing: c03 asli @100k = 182,6 vs 616,2 ms di dua
  run independen. Metrik kasar Day 1 pun akan berubah (400 vs 800). Stable summary sekarang hanya membandingkan state durable
  (static, rc, tabel yang di-rewrite, fingerprint skema/data, versi); varians diukur oleh `corpus --repeat`.
- `docker/Dockerfile` (postgres:16-bookworm + node 22 + python3) dan `docker/docker-compose.yml`, keduanya menjalankan skrip
  yang sama. **Belum di-build**: VPS ini tidak punya docker/podman.

**Kualitas:** pytest **63/63** (unit + integrasi PG), npm 5/5, coverage Python 93% (file baru: publisher 91%, sonar_lane 87%,
morning 92%, night 97%, squawk 97%, prflow 69%), secret scan 0 hit. QG `main`: merah di `68a61bd` → **OK** di `5b49c53`
(new coverage 93,7%, 0 issue). `3f301a6` (new coverage 93,8%) dan commit laporan `a38855e`: check-run Sonar di head SHA **Quality Gate passed**, CI hijau.

## Yang belum / risiko

- Dockerfile belum pernah di-build. Jalur tanpa Docker sudah teruji.
- `orchestrator/*.mjs` dan `scripts/*.py` di luar `sonar.sources` (diuji lewat plug-test/drill, bukan unit test).
- Kriteria tetap berbasis sampling (50 ms). Wait < 50 ms antar sampel bisa tidak terlihat; `blocked_ms_bound` menunjukkan
  batas atasnya.
- Rewrite Tirion dihasilkan sekali (tidak per iterasi malam). Untuk run nyata, tambahkan langkah Tirion di awal kalau ingin
  rewrite segar.
- Kalibrasi 46 iterasi diukur sebelum perbaikan pgbench -d. Overhead klien turun, jadi per iterasi bisa sedikit lebih cepat:
  cek `step_seconds` setelah ±1 jam run nyata.
