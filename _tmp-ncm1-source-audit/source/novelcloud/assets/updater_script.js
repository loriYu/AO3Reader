// icon-color: green; icon-glyph: arrow-down-circle;
// =====================================================
// NCM 主脚本更新器（Scriptable 独立小脚本）
// 作用：从缤纷云备份盘拉取最新的「小说云端管理器_手机版.js」，
//       比对一致就提示已是最新；不一致则覆盖写回脚本目录里的主脚本。
// 首次需手动把本小脚本导进 Scriptable 一次；之后跑它即可更新主脚本，不用开电脑。
// 凭证由电脑端导出时自动写入，别手改。
// =====================================================

// ==================== S3 配置（由电脑端自动写入，别手改） ====================
const S3_ENDPOINT = "__S3_ENDPOINT__";
const S3_ACCESSKEY = "__S3_ACCESSKEY__";
const S3_SECRETKEY = "__S3_SECRETKEY__";
const S3_BUCKET = "__S3_BUCKET__";
const S3_REGION = "__S3_REGION__";

// 主脚本在云端的对象键，以及脚本目录里的文件名（与电脑端 REMOTE_NAME 对齐）
const MAIN_REMOTE_KEY = "小说书库/手机脚本/小说云端管理器_手机版.js";
const MAIN_SCRIPT_FILE = "小说云端管理器_手机版.js";

// ==================== 通用工具 ====================
function trimStr(s) {
  if (s === null || s === undefined) return "";
  return String(s).trim();
}

async function showAlert(title, message) {
  const a = new Alert();
  a.title = title;
  a.message = message;
  a.addAction("确定");
  return await a.present();
}

// 兼容新旧两版 FileManager：读字符串 / 写字符串 / 是否存在
function readStringSafe(fm, path) {
  if (fm.fileExists(path)) {
    if (typeof fm.readString === "function") return fm.readString(path);
    if (typeof fm.readAsString === "function") return fm.readAsString(path);
  }
  return "";
}

function writeStringSafe(fm, path, text) {
  if (typeof fm.writeString === "function") { fm.writeString(path, text); return; }
  if (typeof fm.writeAsString === "function") { fm.writeAsString(path, text); return; }
  throw new Error("当前 Scriptable 版本不支持写脚本文件");
}

// ==================== S3 V4 签名（纯 JS，自包含，对齐桌面 s3.py 口径） ====================
function _utf8Bytes(str) {
  const out = [];
  for (let i = 0; i < str.length; i++) {
    let c = str.charCodeAt(i);
    if (c < 0x80) {
      out.push(c);
    } else if (c < 0x800) {
      out.push(0xc0 | (c >> 6), 0x80 | (c & 0x3f));
    } else if (c >= 0xd800 && c <= 0xdbff) {
      const hi = c, lo = str.charCodeAt(++i);
      c = 0x10000 + ((hi & 0x3ff) << 10) + (lo & 0x3ff);
      out.push(0xf0 | (c >> 18), 0x80 | ((c >> 12) & 0x3f),
        0x80 | ((c >> 6) & 0x3f), 0x80 | (c & 0x3f));
    } else {
      out.push(0xe0 | (c >> 12), 0x80 | ((c >> 6) & 0x3f), 0x80 | (c & 0x3f));
    }
  }
  return new Uint8Array(out);
}

const _SHA_K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
  0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
  0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
  0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
  0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
  0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
  0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
  0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
  0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
]);

function _rotr(x, n) { return (x >>> n) | (x << (32 - n)); }

function _sha256Bytes(bytes) {
  const msg = bytes instanceof Uint8Array ? bytes : _utf8Bytes(String(bytes));
  const bitLen = msg.length * 8;
  let padLen = (56 - (msg.length + 1) % 64 + 64) % 64;
  const total = msg.length + 1 + padLen + 8;
  const buf = new Uint8Array(total);
  buf.set(msg, 0);
  buf[msg.length] = 0x80;
  const dv = new DataView(buf.buffer);
  dv.setUint32(total - 8, Math.floor(bitLen / 0x100000000), false);
  dv.setUint32(total - 4, bitLen >>> 0, false);

  let H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
    0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
  const W = new Uint32Array(64);
  for (let chunk = 0; chunk < total; chunk += 64) {
    for (let t = 0; t < 16; t++) W[t] = dv.getUint32(chunk + t * 4, false);
    for (let t = 16; t < 64; t++) {
      const s0 = _rotr(W[t - 15], 7) ^ _rotr(W[t - 15], 18) ^ (W[t - 15] >>> 3);
      const s1 = _rotr(W[t - 2], 17) ^ _rotr(W[t - 2], 19) ^ (W[t - 2] >>> 10);
      W[t] = (W[t - 16] + s0 + W[t - 7] + s1) >>> 0;
    }
    let [a, b, c, d, e, f, g, h] = H;
    for (let t = 0; t < 64; t++) {
      const S1 = _rotr(e, 6) ^ _rotr(e, 11) ^ _rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const t1 = (h + S1 + ch + _SHA_K[t] + W[t]) >>> 0;
      const S0 = _rotr(a, 2) ^ _rotr(a, 13) ^ _rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const t2 = (S0 + maj) >>> 0;
      h = g; g = f; f = e; e = (d + t1) >>> 0;
      d = c; c = b; b = a; a = (t1 + t2) >>> 0;
    }
    H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0; H[2] = (H[2] + c) >>> 0;
    H[3] = (H[3] + d) >>> 0; H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0;
    H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
  }
  const out = new Uint8Array(32);
  const odv = new DataView(out.buffer);
  for (let i = 0; i < 8; i++) odv.setUint32(i * 4, H[i], false);
  return out;
}

function _toHex(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i++) s += bytes[i].toString(16).padStart(2, "0");
  return s;
}

function _hmacSha256(key, message) {
  let k = key instanceof Uint8Array ? key : _utf8Bytes(String(key));
  const block = 64;
  if (k.length > block) k = _sha256Bytes(k);
  const kPad = new Uint8Array(block);
  kPad.set(k, 0);
  const msg = message instanceof Uint8Array ? message : _utf8Bytes(String(message));
  const inner = new Uint8Array(block + msg.length);
  const outer = new Uint8Array(block + 32);
  for (let i = 0; i < block; i++) {
    inner[i] = kPad[i] ^ 0x36;
    outer[i] = kPad[i] ^ 0x5c;
  }
  inner.set(msg, block);
  outer.set(_sha256Bytes(inner), block);
  return _sha256Bytes(outer);
}

function _signingKey(secret, dateStamp, region) {
  const kDate = _hmacSha256(_utf8Bytes("AWS4" + secret), dateStamp);
  const kRegion = _hmacSha256(kDate, region);
  const kService = _hmacSha256(kRegion, "s3");
  return _hmacSha256(kService, "aws4_request");
}

function _encodeS3Key(remote) {
  const allowed = /[A-Za-z0-9\-_.~]/;
  return remote.split("/").filter(seg => seg.length > 0).map(seg => {
    let out = "";
    for (const ch of seg) {
      if (allowed.test(ch)) out += ch;
      else for (const b of _utf8Bytes(ch)) out += "%" + b.toString(16).padStart(2, "0").toUpperCase();
    }
    return out;
  }).join("/");
}

// ==================== S3 GET（拉取主脚本） ====================
async function s3Get(remoteKey) {
  const key = remoteKey.replace(/^\//, "");
  // 对齐桌面 s3.py：GET 空体也带 x-amz-content-sha256（空体哈希）并纳入签名，
  // 不能用 UNSIGNED-PAYLOAD，否则缤纷云兼容端会拒 403。
  const payloadHash = _toHex(_sha256Bytes(new Uint8Array(0)));

  const now = new Date();
  const pad = n => String(n).padStart(2, "0");
  const amzDate =
    `${now.getUTCFullYear()}${pad(now.getUTCMonth() + 1)}${pad(now.getUTCDate())}` +
    `T${pad(now.getUTCHours())}${pad(now.getUTCMinutes())}${pad(now.getUTCSeconds())}Z`;
  const shortDate = amzDate.slice(0, 8);

  const endpoint = S3_ENDPOINT.replace(/\/+$/, "");
  const host = endpoint.replace(/^https?:\/\//, "").split("/")[0];
  const canonicalURI = `/${S3_BUCKET}/${_encodeS3Key(key)}`;
  const signHeaders = {
    host: host,
    "x-amz-date": amzDate,
    "x-amz-content-sha256": payloadHash
  };
  const signedNames = Object.keys(signHeaders).sort();
  const canonicalHeaders = signedNames.map(n => `${n}:${String(signHeaders[n]).trim()}\n`).join("");
  const signedHeaders = signedNames.join(";");
  const canonicalRequest = ["GET", canonicalURI, "", canonicalHeaders, signedHeaders, payloadHash].join("\n");
  const scope = `${shortDate}/${S3_REGION}/s3/aws4_request`;
  const stringToSign = [
    "AWS4-HMAC-SHA256", amzDate, scope,
    _toHex(_sha256Bytes(_utf8Bytes(canonicalRequest)))
  ].join("\n");
  const kSigning = _signingKey(S3_SECRETKEY, shortDate, S3_REGION);
  const signature = _toHex(_hmacSha256(kSigning, stringToSign));
  const authorization =
    `AWS4-HMAC-SHA256 Credential=${S3_ACCESSKEY}/${scope}, ` +
    `SignedHeaders=${signedHeaders}, Signature=${signature}`;
  const url = `${endpoint}/${S3_BUCKET}/${_encodeS3Key(key)}`;

  const req = new Request(url);
  req.method = "GET";
  req.timeoutInterval = 300;
  req.headers = Object.assign(
    { "Authorization": authorization, "Accept": "application/javascript,text/plain,*/*" },
    signHeaders
  );
  // Scriptable 的 response 不暴露 .text，正文必须用 loadString() 取字符串
  let text = "";
  try {
    text = await req.loadString();
  } catch (e) {
    text = "";
  }
  const code = req.response ? req.response.statusCode : 0;
  if (code < 200 || code >= 300) {
    throw new Error(`拉取主脚本失败：HTTP ${code}`);
  }
  return text;
}

// 远程内容必须像一份主脚本，防止把 403/错误页文本写进去
function looksLikeMainScript(text) {
  return typeof text === "string" && text.length > 500 &&
    text.includes("S3_ACCESSKEY") && text.includes("await main()");
}

function extractStamp(text) {
  const m = String(text || "").match(/RULES_STAMP\s*=\s*"([^"]*)"/);
  return m ? m[1] : "（未取到规则指纹）";
}

// ==================== 可用文件管理器 ====================
// 官方口径：脚本存在 documentsDirectory()；开了 iCloud 即在 iCloud documents，
// 否则在本地 documents。目录归属无法靠开关常量判定，所以 iCloud/local 双份对齐：
// 哪边残留旧副本就覆盖哪边，被删就在哪边重建，避免误判"已是最新"而漏掉列表实际加载的目录。
function candidateManagers() {
  const list = [];
  try {
    if (typeof FileManager.iCloud === "function") {
      const ic = FileManager.iCloud();
      if (ic) list.push({ fm: ic, stored: "iCloud" });
    }
  } catch (e) {
    // iCloud 未启用：FileManager.iCloud() 会抛错，跳过
  }
  if (typeof FileManager.local === "function") {
    list.push({ fm: FileManager.local(), stored: "本地" });
  }
  return list;
}

function listJsFiles(fm, dir) {
  try {
    return fm.listContents(dir).filter(n => /\.js$/i.test(n)).join("、");
  } catch (e) {
    return "（读不到目录）";
  }
}

// ==================== 主程序 ====================
async function main() {
  // 占位符检测：只认未替换的 __S3_ 前缀，不能拿真实账号做比较条件
  const cfgPlaceholder =
    /^__S3_/.test(S3_ENDPOINT) || /^__S3_/.test(S3_ACCESSKEY) ||
    /^__S3_/.test(S3_SECRETKEY) || /^__S3_/.test(S3_BUCKET) ||
    /^__S3_/.test(S3_REGION);
  if (cfgPlaceholder || !S3_ACCESSKEY || !S3_SECRETKEY || !S3_BUCKET) {
    await showAlert("请先填写 S3 配置", "更新器开头的凭证没写进去：请用电脑端「书库 → 导出手机脚本」重新生成一份导入。");
    return;
  }

  let remoteText;
  try {
    remoteText = await s3Get(MAIN_REMOTE_KEY);
  } catch (e) {
    await showAlert("更新失败", `拉取云端主脚本出错：${e.message}`);
    return;
  }

  if (!looksLikeMainScript(remoteText)) {
    await showAlert("更新中止", "云端拉到的内容不像主脚本（可能是错误页或 403），已保留本地主脚本不动。");
    return;
  }

  const remoteStamp = extractStamp(remoteText);
  const managers = candidateManagers();
  const report = [];
  let anyWritten = false;

  const hasIcloud = managers.some(m => m.stored === "iCloud");
  for (const m of managers) {
    const dir = m.fm.documentsDirectory();
    const path = m.fm.joinPath(dir, MAIN_SCRIPT_FILE);
    const isIcloud = m.stored === "iCloud";

    // iCloud 在用时，本地 AppGroup 目录只是历史残留位置（列表不加载）：
    // 不往本地写主脚本，删掉本地残留副本，避免下次又拿本地那份误判"已一致"。
    if (!isIcloud && hasIcloud) {
      if (m.fm.fileExists(path)) {
        try {
          if (typeof m.fm.remove === "function") { m.fm.remove(path); }
          report.push("本地：已清理残留主脚本");
        } catch (e) {
          report.push(`本地：残留清理失败（${e.message}）`);
        }
      } else {
        report.push("本地：无残留");
      }
      continue;
    }

    let existing = "";
    if (m.fm.fileExists(path)) {
      if (typeof m.fm.downloadFileFromiCloud === "function") {
        try { await m.fm.downloadFileFromiCloud(path); } catch (e) {}
      }
      existing = readStringSafe(m.fm, path);
    }
    if (existing && existing === remoteText) {
      report.push(`${m.stored}：已一致`);
      continue;
    }
    const action = existing ? "已覆盖" : "已新建";
    try {
      writeStringSafe(m.fm, path, remoteText);
      report.push(`${m.stored}：${action}`);
      anyWritten = true;
    } catch (e) {
      report.push(`${m.stored}：写入失败（${e.message}）`);
    }
  }

  const detail = managers
    .map(m => {
      const dir = m.fm.documentsDirectory();
      return `${m.stored}\n  路径：${dir}\n  脚本：${listJsFiles(m.fm, dir)}`;
    })
    .join("\n\n");
  await showAlert(
    anyWritten ? "更新完成" : "已是最新",
    `主脚本已对齐到所有可用目录。\n${report.join("\n")}\n规则指纹：${remoteStamp}\n\n目录现有脚本：\n${detail}\n\n下次运行「${MAIN_SCRIPT_FILE.replace(/\.js$/, "")}」即生效。`
  );
}

await main();
