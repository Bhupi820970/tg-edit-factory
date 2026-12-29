#!/usr/bin/env node
/**
 * Telegram upload / download / message helper for the clone engine (gramJS, data-only arguments).
 *
 *   node tg_io.js upload   <chatId> <file> [caption]
 *   node tg_io.js download <chatId> <msgId> <outPath>
 *   node tg_io.js message  <chatId> <text>
 *
 * Session: env TG_SESSION (never printed). API credentials: env TG_API_ID / TG_API_HASH.
 */
const fs = require("fs");
const path = require("path");
const J = (process.env.TG_JS_DIR ? process.env.TG_JS_DIR.replace(/\/?$/, "/") : (fs.existsSync(path.join(__dirname, "tgjs", "node_modules", "telegram")) ? path.join(__dirname, "tgjs") + "/" : "/workspace/song_upload_job/"));
require(path.join(J, "wsmap.js"));
const { TelegramClient } = require(J + "node_modules/telegram");
const { StringSession } = require(J + "node_modules/telegram/sessions");
const { PromisedWebSockets } = require(J + "node_modules/telegram/extensions");
const { ConnectionTCPObfuscated } = require(J + "node_modules/telegram/network/connection");

function norm(id) { return String(id).replace(/^-100/, "").replace(/^-/, ""); }

async function findChat(client, chatArg) {
  const dialogs = await client.getDialogs({ limit: 500 });
  const d = dialogs.find(d => d.title === chatArg || norm(d.id) === norm(chatArg));
  if (!d) throw new Error("Chat not found: " + chatArg);
  return d.entity;
}

(async () => {
  const [cmd, chatArg, a, b] = process.argv.slice(2);
  if (!["upload", "download", "message"].includes(cmd) || !chatArg) {
    console.error("usage: tg_io.js upload|download|message ...");
    process.exit(2);
  }
  const sess = (process.env.TG_SESSION && process.env.TG_SESSION.trim()) || fs.readFileSync(process.env.TG_SESSION_FILE || "/workspace/secrets/tg_session.txt", "utf8").trim();
  const client = new TelegramClient(new StringSession(sess), parseInt(process.env.TG_API_ID, 10), process.env.TG_API_HASH,
    { useWSS: true, connectionRetries: 6, networkSocket: PromisedWebSockets, connection: ConnectionTCPObfuscated, requestRetries: 5 });
  client.setLogLevel("none");
  await client.connect();
  const entity = await findChat(client, chatArg);
  if (cmd === "upload") {
    if (!a || !fs.existsSync(a)) throw new Error("file missing: " + a);
    const mb = (fs.statSync(a).size / 1048576).toFixed(1);
    const msg = await client.sendFile(entity, {
      file: a, caption: b || path.basename(a), forceDocument: false, supportsStreaming: true, workers: 4,
    });
    console.log("UPLOADED " + path.basename(a) + " " + mb + "MB msg_id=" + msg.id);
  } else if (cmd === "download") {
    const msgId = parseInt(a, 10);
    if (!Number.isInteger(msgId) || !b) throw new Error("download needs msgId and outPath");
    const msgs = await client.getMessages(entity, { ids: [msgId] });
    if (!msgs[0] || !msgs[0].media) throw new Error("message has no media: " + msgId);
    await client.downloadMedia(msgs[0], { outputFile: b });
    console.log("DOWNLOADED msg_id=" + msgId + " -> " + b + " " + fs.statSync(b).size + " bytes");
  } else if (cmd === "message") {
    const text = String(a || "").slice(0, 4000);
    const msg = await client.sendMessage(entity, { message: text });
    console.log("MESSAGE_SENT msg_id=" + msg.id);
  }
  await client.disconnect();
  process.exit(0);
})().catch(e => { console.error("tg_io error:", e && e.message ? e.message : e); process.exit(1); });
