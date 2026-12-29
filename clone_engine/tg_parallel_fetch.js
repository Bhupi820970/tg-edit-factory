#!/usr/bin/env node
/**
 * Parallel Telegram range fetcher (ONE TelegramClient session, wrapped in flock /tmp/tg_session.lock).
 * Opens N parallel MTProtoSender data pipes on the SAME authorized session (default 4, max 6)
 * so concurrent ffmpeg range jobs achieve true multi-pipe throughput with automatic per-pipe
 * reconnect on hanging states, block-level retries, and throughput logging.
 *
 * Usage:
 *   flock /tmp/tg_session.lock node tg_parallel_fetch.js <msgId> <jobs.json> --chat <chatId> [--copy] [--concurrency 4]
 */
const fs = require("fs");
const http = require("http");
const { spawn } = require("child_process");
const path = require("path");
// Local gramJS install: TG_JS_DIR, else ./tgjs next to this script (npm install telegram there), else the box folder.
const J = (process.env.TG_JS_DIR ? process.env.TG_JS_DIR.replace(/\/?$/, "/") : (fs.existsSync(path.join(__dirname, "tgjs", "node_modules", "telegram")) ? path.join(__dirname, "tgjs") + "/" : "/workspace/song_upload_job/"));
if (!fs.existsSync(path.join(J, "wsmap.js"))) fs.copyFileSync(path.join(__dirname, "tgjs", "wsmap.js"), path.join(J, "wsmap.js"));
require(J + "wsmap");
const bigInt = require(J + "node_modules/big-integer");
const { TelegramClient, Api } = require(J + "node_modules/telegram");
const { StringSession } = require(J + "node_modules/telegram/sessions");
const { PromisedWebSockets } = require(J + "node_modules/telegram/extensions");
const { ConnectionTCPObfuscated } = require(J + "node_modules/telegram/network/connection");

const CHUNK = 512 * 1024;

function withTimeout(promise, ms, label) {
  return Promise.race([
    promise,
    new Promise((_, rej) => setTimeout(() => rej(new Error("Timeout: " + label)), ms)),
  ]);
}

function getArg(flag, defVal) {
  const i = process.argv.indexOf(flag);
  return i !== -1 && i + 1 < process.argv.length ? process.argv[i + 1] : defVal;
}

async function runFfmpeg(url, job, copyCodec) {
  return new Promise((resolve) => {
    const args = [
      "-y", "-v", "error",
      "-seekable", "1",
      "-ss", Math.max(0, job.t).toFixed(3),
      "-i", url,
      "-t", job.d.toFixed(3),
      "-map", "0:v:0", "-map", "0:a?",
    ];
    if (copyCodec) {
      args.push("-c:v", "copy", "-c:a", "copy", job.out);
    } else {
      args.push("-c:v", "libx264", "-preset", "ultrafast", "-crf", "14", "-pix_fmt", "yuv420p", job.out);
    }
    const p = spawn("ffmpeg", args, { stdio: ["ignore", "pipe", "pipe"] });
    let err = "";
    p.stderr.on("data", c => err += c.toString());
    const timer = setTimeout(() => { try { p.kill("SIGKILL"); } catch (_) {} }, 900000);
    p.on("close", code => { clearTimeout(timer); resolve({ code, err }); });
  });
}

(async () => {
  const msgId = parseInt(process.argv[2], 10);
  const jobsPath = process.argv[3];
  const copyCodec = process.argv.includes("--copy");
  const chatArg = getArg("--chat", process.env.TG_CHAT_ID || "");
  const concurrency = Math.max(1, Math.min(6, parseInt(getArg("--concurrency", "4"), 10)));
  const jobs = JSON.parse(fs.readFileSync(jobsPath, "utf8"));

  const sess = (process.env.TG_SESSION && process.env.TG_SESSION.trim()) || fs.readFileSync(process.env.TG_SESSION_FILE || "/workspace/secrets/tg_session.txt", "utf8").trim();
  const client = new TelegramClient(
    new StringSession(sess),
    parseInt(process.env.TG_API_ID, 10),
    process.env.TG_API_HASH,
    { useWSS: true, connectionRetries: 6, networkSocket: PromisedWebSockets, connection: ConnectionTCPObfuscated, requestRetries: 5 }
  );
  client.setLogLevel("none");
  await client.connect();

  const dialogs = await client.getDialogs({ limit: 100 });
  const vault = dialogs.find(d =>
    d.title === chatArg || String(d.id) === String(chatArg) || String(d.id) === "-100" + String(chatArg).replace(/^-100/, "")
  )?.entity;
  if (!vault) throw new Error("Vault chat not found: " + chatArg);

  const msgs = await client.getMessages(vault, { ids: [msgId] });
  const doc = msgs[0].media.document;
  const totalSize = Number(doc.size);
  const fnAttr = (doc.attributes || []).find(a => a.className === "DocumentAttributeFilename");
  const ext = fnAttr && fnAttr.fileName.includes(".") ? "." + fnAttr.fileName.split(".").pop() : ".mkv";
  console.log(`[tg_parallel_fetch] msg=${msgId} file=${fnAttr?.fileName || ""} size=${Math.round(totalSize/1048576)}MB dc=${doc.dcId} pipes=${concurrency}`);

  // Record exact source identity for the reusable movie-index cache key.
  const metadataPath = jobsPath + ".source.json";
  fs.writeFileSync(metadataPath, JSON.stringify({
    chat_id: String(chatArg), msg_id: msgId, file_size: totalSize,
    filename: fnAttr ? fnAttr.fileName : ""
  }, null, 2));

  const location = new Api.InputDocumentFileLocation({
    id: doc.id, accessHash: doc.accessHash, fileReference: doc.fileReference, thumbSize: ""
  });

  // Ensure auth key for doc.dcId is exported once, then open N parallel MTProtoSender data pipes on the SAME session
  const baseSender = await client.getSender(doc.dcId);
  const pipes = [{ id: 0, sender: baseSender, busy: false }];
  for (let i = 1; i < concurrency; i++) {
    try {
      const s = client._createExportedSender(doc.dcId);
      await withTimeout(client._connectSender(s, doc.dcId), 20000, "connectPipe" + i);
      pipes.push({ id: i, sender: s, busy: false });
    } catch (e) {
      console.error(`[tg_parallel_fetch] pipe ${i} connect warning: ${e.message}`);
    }
  }
  console.log(`[tg_parallel_fetch] active parallel data pipes: ${pipes.length}`);

  const waiters = [];
  function acquirePipe() {
    const free = pipes.find(p => !p.busy);
    if (free) { free.busy = true; return Promise.resolve(free); }
    return new Promise(r => waiters.push(r));
  }
  function releasePipe(p) {
    if (waiters.length) {
      waiters.shift()(p);
    } else {
      p.busy = false;
    }
  }
  async function repairPipe(p) {
    try { if (p.sender && p.sender.disconnect) await p.sender.disconnect().catch(() => {}); } catch (_) {}
    try {
      const ns = client._createExportedSender(doc.dcId);
      await withTimeout(client._connectSender(ns, doc.dcId), 20000, "reconnectPipe" + p.id);
      p.sender = ns;
    } catch (_) {
      p.sender = await client.getSender(doc.dcId);
    }
  }

  let bytesFetched = 0;
  const cache = new Map();
  const inflight = new Map();

  async function fetchOnce(alignedOffset) {
    for (let retry = 0; retry < 5; retry++) {
      const pipe = await acquirePipe();
      try {
        const res = await withTimeout(
          client.invokeWithSender(
            new Api.upload.GetFile({ location, offset: bigInt(alignedOffset), limit: CHUNK, precise: true }),
            pipe.sender
          ),
          25000,
          `GetFile@${alignedOffset}:p${pipe.id}`
        );
        const buf = Buffer.from(res.bytes);
        bytesFetched += buf.length;
        releasePipe(pipe);
        return buf;
      } catch (e) {
        await repairPipe(pipe);
        releasePipe(pipe);
        if (retry === 4) throw e;
        await new Promise(r => setTimeout(r, 300 * (retry + 1)));
      }
    }
  }

  function getBlock(alignedOffset) {
    if (alignedOffset >= totalSize) return Promise.resolve(Buffer.alloc(0));
    if (cache.has(alignedOffset)) return Promise.resolve(cache.get(alignedOffset));
    if (inflight.has(alignedOffset)) return inflight.get(alignedOffset);
    const p = fetchOnce(alignedOffset).then(buf => {
      if (cache.size > 160) cache.delete(cache.keys().next().value);
      cache.set(alignedOffset, buf);
      return buf;
    }).finally(() => inflight.delete(alignedOffset));
    inflight.set(alignedOffset, p);
    return p;
  }

  const server = http.createServer(async (req, res) => {
    try {
      let start = 0, end = totalSize - 1;
      const range = req.headers.range;
      if (range && range.startsWith("bytes=")) {
        const parts = range.replace("bytes=", "").split("-");
        start = parseInt(parts[0], 10) || 0;
        end = parts[1] ? Math.min(parseInt(parts[1], 10), totalSize - 1) : totalSize - 1;
      }
      const len = Math.max(0, end - start + 1);
      const headers = {
        "Content-Type": "application/octet-stream",
        "Accept-Ranges": "bytes",
        "Content-Length": String(len),
      };
      if (range) headers["Content-Range"] = `bytes ${start}-${end}/${totalSize}`;
      res.writeHead(range ? 206 : 200, headers);
      if (req.method === "HEAD" || len === 0) { res.end(); return; }

      let pos = start;
      let closed = false;
      let seqBlocks = 0;
      req.on("close", () => { closed = true; });
      while (pos <= end && !closed) {
        const aligned = pos - (pos % CHUNK);
        if (seqBlocks >= 2) {
          for (let k = 1; k <= 3; k++) {
            if (aligned + k * CHUNK <= end) getBlock(aligned + k * CHUNK).catch(() => {});
          }
        }
        const block = await getBlock(aligned);
        if (!block || block.length === 0) break;
        const sliceStart = pos - aligned;
        const want = Math.min(block.length - sliceStart, end - pos + 1);
        if (want <= 0) break;
        const outBuf = block.subarray(sliceStart, sliceStart + want);
        if (!res.write(outBuf)) await new Promise(r => res.once("drain", r));
        pos += want;
        seqBlocks++;
      }
      if (!closed) res.end();
    } catch (e) {
      try { res.end(); } catch (_) {}
    }
  });

  await new Promise(r => server.listen(0, "127.0.0.1", r));
  const port = server.address().port;
  const url = `http://127.0.0.1:${port}/src${ext}`;

  let ok = 0;
  let nextIdx = 0;
  const t0 = Date.now();

  async function worker(wid) {
    while (true) {
      const idx = nextIdx++;
      if (idx >= jobs.length) break;
      const job = jobs[idx];
      if (fs.existsSync(job.out) && fs.statSync(job.out).size > 10000) {
        console.log(`[w${wid}] SKIP exists: ${job.out}`);
        ok++;
        continue;
      }
      const jt0 = Date.now();
      let success = false;
      for (let attempt = 0; attempt < 3; attempt++) {
        const r = await runFfmpeg(url, job, copyCodec);
        if (r.code === 0 && fs.existsSync(job.out) && fs.statSync(job.out).size > 10000) {
          const kb = Math.round(fs.statSync(job.out).size / 1024);
          const sec = ((Date.now() - jt0) / 1000).toFixed(1);
          console.log(`[w${wid}] OK: ${job.out} ${kb}KB in ${sec}s`);
          ok++;
          success = true;
          break;
        } else {
          console.error(`[w${wid}] RETRY(${attempt+1}) ${job.out} code=${r.code} ${r.err.slice(0, 160)}`);
          try { fs.unlinkSync(job.out); } catch (_) {}
        }
      }
      if (!success) console.error(`[w${wid}] FAIL: ${job.out}`);
    }
  }

  await Promise.all(Array.from({ length: Math.min(concurrency, jobs.length) }, (_, i) => worker(i + 1)));
  server.close();
  for (const p of pipes.slice(1)) {
    try { await p.sender.disconnect().catch(() => {}); } catch (_) {}
  }
  const elapsed = Math.max(0.1, (Date.now() - t0) / 1000);
  const mb = bytesFetched / 1048576;
  console.log(`DONE ${ok}/${jobs.length} fetched=${mb.toFixed(1)}MB elapsed=${elapsed.toFixed(1)}s speed=${(mb/elapsed).toFixed(2)}MB/s`);
  await client.disconnect();
  process.exit(ok === jobs.length ? 0 : 1);
})().catch(e => { console.error(e); process.exit(1); });
