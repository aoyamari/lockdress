// Overnight run on @future-agi/omega-core 1.5.0: every corpus entry x iteration is one Omega tool step
// (checkpoint "sync" to a FileWorkflowRunStore) that calls `python -m lockdress_py.night entry ...`; the Python
// ledger (JSONL + fsync) makes each step idempotent. kill -9 at any point, rerun with the same --name: finished
// steps come back from the ledger, only the interrupted step is redone.
//
// Per iteration: every corpus entry, then one fresh Tirion rewrite (rotating over the migrations that have an
// accepted tirion_rewrite.py; candidates go to runs/<name>/tirion/, never corpus/), then a heartbeat that commits
// runs/<name>/{ledger,events}.jsonl to the branch night/<name> and pushes it (failure tolerant, never forced, the
// checked-out branch and its working tree are not touched). Last steps: morning report, verify-run.
// LOCKDRESS_NIGHT_DEADLINE_EPOCH (Unix seconds): past it, entry/tirion steps record {"skipped":"deadline"} quickly,
// so the report, verify and the final heartbeat still run and the workflow ends `succeeded`.
//
// node orchestrator/night.mjs --name YYYY-MM-DD[-tag] [--iterations 1] [--scale 1m] [--profiles oltp,longread,idle]
//      [--rewrites tirion] [--crash c01_index_plain] [--slugs c01_index_plain,c03_fk_validate]
//      [--tirion on|off] [--heartbeat-branch night/<name>]
import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, statfsSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import {
  createOmega, createWorkflowCheckpointer, defineWorkflow, FileWorkflowRunStore, jsonObjectSchema, tool, toolStep,
} from "@future-agi/omega-core";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const PY = join(ROOT, ".venv/bin/python");

function parseArgs(argv) {
  const o = {
    iterations: 1, scale: "1m", profiles: "oltp,longread,idle", rewrites: "tirion", crash: "c01_index_plain", slugs: "",
    tirion: "on", "heartbeat-branch": "",
  };
  for (let i = 0; i < argv.length; i += 2) {
    const k = argv[i].replace(/^--/, "");
    if (!(k === "name" || k in o)) throw new Error(`unknown option ${argv[i]}`);
    o[k] = argv[i + 1];
  }
  // the run directory is runs/<name>, and <name> starts with the date: runs/2026-12-19/morning-report.md
  if (!o.name || !/^\d{4}-\d{2}-\d{2}[\w.-]*$/.test(o.name)) throw new Error("usage: night.mjs --name YYYY-MM-DD[-tag] [options]");
  if (o["heartbeat-branch"] && !/^night\/[A-Za-z0-9][\w.-]*$/.test(o["heartbeat-branch"])) {
    throw new Error("--heartbeat-branch must look like night/<name>");
  }
  o.iterations = Number(o.iterations);
  return o;
}

const opts = parseArgs(process.argv.slice(2));
const out = join(ROOT, "runs", opts.name);
mkdirSync(out, { recursive: true });
const ledger = join(out, "ledger.jsonl");
const env = { ...process.env, LOCKDRESS_PLUG: "1", PYTHONPATH: ROOT };
const diskFreeGb = () => {
  const s = statfsSync(ROOT);
  return Math.round((s.bavail * s.bsize) / 1e7) / 100;
};
const events = (rec) => appendFileSync(join(out, "events.jsonl"), JSON.stringify({ ...rec, ts: Date.now(), pid: process.pid }) + "\n");
const byName = (a, b) => a.localeCompare(b, "en");
const git = (...a) => spawnSync("/usr/bin/git", ["-C", ROOT, ...a], { encoding: "utf8" });
const sha256 = (p) => createHash("sha256").update(readFileSync(p)).digest("hex");

function provenance() {
  const corpus = {}, tirion = {};
  for (const d of readdirSync(join(ROOT, "corpus")).sort(byName)) {
    const dir = join(ROOT, "corpus", d);
    if (!existsSync(join(dir, "meta.json"))) continue;
    for (const f of readdirSync(dir).filter((x) => x.endsWith(".py")).sort(byName)) {
      corpus[`corpus/${d}/${f}`] = sha256(join(dir, f));
      if (f === "tirion_rewrite.py") tirion[`corpus/${d}/${f}`] = corpus[`corpus/${d}/${f}`];
    }
  }
  return {
    git_head: git("rev-parse", "HEAD").stdout.trim(),
    git_dirty: git("status", "--porcelain", "--untracked-files=no").stdout.trim() !== "",
    corpus_sha256: corpus, tirion_rewrite_sha256: tirion,
  };
}

const sw = spawnSync(PY, ["-m", "lockdress_py.night", "sweep"], { cwd: ROOT, env, encoding: "utf8" });
if (sw.status !== 0) throw new Error(`sweep failed: ${sw.stderr}`);
const deadline = process.env.LOCKDRESS_NIGHT_DEADLINE_EPOCH ? Number(process.env.LOCKDRESS_NIGHT_DEADLINE_EPOCH) : null;
events({ event: "start", sweep: JSON.parse(sw.stdout), opts, deadline_epoch: deadline, disk_free_gb: diskFreeGb(), ...provenance() });

function runPy(args) {
  return new Promise((ok) => {
    const p = spawn(PY, args, { cwd: ROOT, env, stdio: ["ignore", "pipe", "pipe"] });
    let so = "", se = "";
    p.stdout.on("data", (b) => (so += b));
    p.stderr.on("data", (b) => (se += b));
    p.on("close", (code) => ok({ code, so, se }));
  });
}

const nightTool = tool({
  name: "lockdress_night_step",
  description: "Run one idempotent Lockdress overnight step (ledger-guarded).",
  inputSchema: jsonObjectSchema({}, { additionalProperties: true }),
  annotations: { idempotent: true, readOnly: false, destructive: false, risk: "low" },
  async execute(input) {
    const t0 = Date.now();
    const { code, so, se } = await runPy(input.args);
    if (code !== 0) {
      events({ event: "step_failed", key: input.step, rc: code, ms: Date.now() - t0, disk_free_gb: diskFreeGb() });
      throw new Error(`${input.step} rc=${code}: ${se.slice(-800)}`);
    }
    const r = JSON.parse(so.trim().split("\n").pop());
    const rec = { event: "step", key: r.key ?? input.step, step: input.step, ran: r.ran, ms: Date.now() - t0, disk_free_gb: diskFreeGb() };
    if (input.injected_crash) rec.injected_crash = true;
    for (const f of ["skipped", "ok", "tirion", "diagnose", "verify_ok", "verdict"]) if (r[f] !== undefined) rec[f] = r[f];
    events(rec);
    if (r.tirion === "tirion_unavailable") events({ event: "tirion_unavailable", key: rec.key });
    return r;
  },
});

const branch = opts["heartbeat-branch"];
async function heartbeat(label) {
  const t0 = Date.now();
  const { code, so, se } = await runPy(["-m", "lockdress_py.night", "heartbeat", "--branch", branch, "--name", opts.name,
    "--run-dir", out, "--label", label, "--ledger", ledger]);
  let r;
  try {
    r = JSON.parse(so.trim().split("\n").pop());
  } catch {
    r = { pushed: false, ran: true, error: `rc=${code}: ${se.slice(-300)}` };
  }
  // ran === false: this heartbeat is already `done` in the ledger (resume replay), nothing was committed or pushed
  if (r.ran !== false) events({ event: "heartbeat", label, pushed: !!r.pushed, commit: r.commit, error: r.error, ms: Date.now() - t0 });
  return r;
}

// a heartbeat never fails the run: a push error is an event, the next heartbeat pushes the backlog
const heartbeatTool = tool({
  name: "lockdress_night_heartbeat",
  description: "Commit + push run summaries to night/<name> (failure tolerant).",
  inputSchema: jsonObjectSchema({}, { additionalProperties: true }),
  annotations: { idempotent: true, readOnly: false, destructive: false, risk: "low" },
  async execute(input) {
    const t0 = Date.now();
    const r = await heartbeat(input.label);
    events({ event: "step", key: r.key ?? `night|heartbeat|${input.label}`, step: input.step, ran: r.ran !== false, ms: Date.now() - t0, disk_free_gb: diskFreeGb(), pushed: !!r.pushed });
    return { pushed: !!r.pushed, ran: r.ran !== false };
  },
});

const slugs = opts.slugs ? opts.slugs.split(",") : readdirSync(join(ROOT, "corpus")).filter((d) => /^c\d\d_/.test(d)).sort(byName);
const tirionSlugs = readdirSync(join(ROOT, "corpus")).filter((d) => /^c\d\d_/.test(d) && existsSync(join(ROOT, "corpus", d, "tirion_rewrite.py"))).sort(byName);
const common = ["--ledger", ledger, "--out", out, "--scale", opts.scale];
const nightArgs = (...a) => ["-m", "lockdress_py.night", ...a];
const steps = [];
const add = (id, args, extra = {}) => steps.push(toolStep(id, nightTool, { arguments: { args, step: id, ...extra } }));
for (let it = 1; it <= opts.iterations; it++) {
  for (const slug of slugs) {
    add(`i${it}__${slug}`, nightArgs("entry", ...common, "--rewrites", opts.rewrites, "--slug", slug, "--iter", String(it), "--profiles", opts.profiles));
  }
  if (it === 1 && opts.crash) {
    add(`crash__${opts.crash}`, nightArgs("crash", ...common, "--rewrites", opts.rewrites, "--slug", opts.crash), { injected_crash: true });
  }
  if (opts.tirion === "on" && tirionSlugs.length) {
    const slug = tirionSlugs[(it - 1) % tirionSlugs.length];
    add(`i${it}__tirion__${slug}`, nightArgs("tirion", ...common, "--slug", slug, "--iter", String(it), "--profiles", opts.profiles));
  }
  if (branch) {
    const id = `heartbeat__i${it}`;
    steps.push(toolStep(id, heartbeatTool, { arguments: { label: `i${it}`, step: id } }));
  }
}
add("morning_report", nightArgs("report", "--ledger", ledger, "--out", out));
add("verify_run", ["-m", "lockdress_py.verify_run", out]);

const workflow = defineWorkflow({ name: `lockdress-night-${opts.name}`, steps });
const app = createOmega({});
const store = new FileWorkflowRunStore(join(out, "omega-store.json"));
const run = await app.runWorkflow(workflow, "night", {
  threadId: `lockdress-night-${opts.name}`,
  checkpointer: createWorkflowCheckpointer({ store, durability: "sync" }),
  maxSupersteps: steps.length + 4,
});
events({ event: "end", status: run.status, disk_free_gb: diskFreeGb() });
writeFileSync(join(out, "night.json"), JSON.stringify({ status: run.status, steps: steps.length, name: opts.name }, null, 2));
if (run.status === "succeeded") {
  await runPy(["-m", "lockdress_py.verify_run", out]); // refresh verify.json so it sees the `end` event
  if (branch) await heartbeat("final");
}
if (run.status !== "succeeded") {
  console.error(JSON.stringify(run.output));
  process.exit(1);
}
console.log(`night ${opts.name}: ${run.status} (${steps.length} steps)`);
