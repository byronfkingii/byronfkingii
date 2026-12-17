const http = require("http");
const fs = require("fs");
const path = require("path");

const PORT = process.env.PORT || 10000;
const ROOT = path.join(__dirname, "public");
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
  ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".json": "application/json",
  ".webp": "image/webp", ".txt": "text/plain; charset=utf-8", ".mp4": "video/mp4" };

// The globe's daily data (yesterday's clouds, rain and snow, wind, currents, snow and sea ice) is rebuilt
// every morning by .github/workflows/earth-daily.yml and published to the "earth-data" branch.
// Requests for /earth/data/<file> are served from that branch and kept in memory for an hour.
const DATA_URL = process.env.EARTH_DATA_URL || "https://raw.githubusercontent.com/byronfkingii/byronfkingii/earth-data/";
const DATA_FILES = new Set(["meta.json", "catlas.webp", "pratlas.webp", "windatlas.webp", "curatlas.webp", "cryo2.png"]);
const cache = new Map();   // name -> { at, body, type }

// Starting view for the globe: approximate visitor location from the IP address, looked up locally in the
// free DB-IP City Lite database (CC BY 4.0, downloaded at build time). Nothing is logged or stored.
let geo = null;
try { const { Reader } = require("mmdb-lib"); geo = new Reader(fs.readFileSync(path.join(__dirname, "geo", "db.mmdb"))); }
catch (e) { console.log("No IP location database; the globe falls back to the visitor's time zone"); }
function whereami(req, res) {
  const fwd = (req.headers["x-forwarded-for"] || "").split(",")[0].trim();
  const ip = (fwd || req.socket.remoteAddress || "").replace(/^::ffff:/, "");
  let out = {};
  try {
    const r = geo && ip ? geo.get(ip) : null;
    if (r && r.location) out = { lat: Math.round(r.location.latitude * 10) / 10, lon: Math.round(r.location.longitude * 10) / 10,
      place: (r.city && r.city.names && r.city.names.en) || "", country: (r.country && r.country.iso_code) || "" };
  } catch (e) {}
  res.writeHead(200, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(JSON.stringify(out));
}

async function serveData(name, res) {
  if (!DATA_FILES.has(name)) { res.writeHead(404); return res.end("Not found"); }
  const local = path.join(ROOT, "earth", "data", name);         // a local copy wins (for testing)
  if (fs.existsSync(local)) return send(res, fs.readFileSync(local), TYPES[path.extname(name)], 300);
  const hit = cache.get(name);
  if (hit && Date.now() - hit.at < 3600e3) return send(res, hit.body, hit.type, 3600);
  try {
    const r = await fetch(DATA_URL + name);
    if (!r.ok) throw new Error("HTTP " + r.status);
    const body = Buffer.from(await r.arrayBuffer());
    const type = TYPES[path.extname(name)];
    cache.set(name, { at: Date.now(), body, type });
    send(res, body, type, 3600);
  } catch (e) {
    if (hit) return send(res, hit.body, hit.type, 600);          // stale copy beats nothing
    res.writeHead(502, { "Content-Type": "text/plain" }); res.end("Data unavailable");
  }
}
function send(res, body, type, maxAge) {
  res.writeHead(200, { "Content-Type": type || "application/octet-stream", "Cache-Control": "public, max-age=" + maxAge });
  res.end(body);
}

// Videos are sent in byte ranges: phones (iOS Safari in particular) will not play a video without them.
function sendVideo(req, res, file) {
  fs.stat(file, (err, st) => {
    if (err || !st.isFile()) { res.writeHead(404, { "Content-Type": "text/plain" }); return res.end("Not found"); }
    const headers = { "Content-Type": "video/mp4", "Accept-Ranges": "bytes", "Cache-Control": "public, max-age=604800" };
    const m = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range || "");
    if (!m || (m[1] === "" && m[2] === "")) {
      res.writeHead(200, { ...headers, "Content-Length": st.size });
      return req.method === "HEAD" ? res.end() : fs.createReadStream(file).pipe(res);
    }
    let start, end;
    if (m[1] === "") { start = Math.max(0, st.size - Number(m[2])); end = st.size - 1; }   // last N bytes
    else { start = Number(m[1]); end = m[2] === "" ? st.size - 1 : Math.min(Number(m[2]), st.size - 1); }
    if (start >= st.size || start > end) {
      res.writeHead(416, { "Content-Range": "bytes */" + st.size }); return res.end();
    }
    res.writeHead(206, { ...headers, "Content-Range": `bytes ${start}-${end}/${st.size}`, "Content-Length": end - start + 1 });
    if (req.method === "HEAD") return res.end();
    fs.createReadStream(file, { start, end }).pipe(res);
  });
}

http.createServer((req, res) => {
  let urlPath;
  try { urlPath = decodeURIComponent(req.url.split("?")[0]); } catch (e) { res.writeHead(400); return res.end("Bad request"); }
  if (urlPath === "/earth/whereami") return whereami(req, res);
  if (urlPath.startsWith("/earth/data/")) return serveData(urlPath.slice("/earth/data/".length), res);
  if (urlPath === "/earth") { res.writeHead(301, { Location: "/earth/" }); return res.end(); }
  if (urlPath.endsWith("/")) urlPath += "index.html";
  const file = path.normalize(path.join(ROOT, urlPath));
  if (file !== ROOT && !file.startsWith(ROOT + path.sep)) { res.writeHead(403); return res.end("Forbidden"); }
  let target = file;
  try { if (fs.statSync(target).isDirectory()) target = path.join(target, "index.html"); } catch (e) {}
  if (path.extname(target) === ".mp4") return sendVideo(req, res, target);
  fs.readFile(target, (err, data) => {
    if (err) { res.writeHead(404, { "Content-Type": "text/plain" }); return res.end("Not found"); }
    const ext = path.extname(target);
    const headers = { "Content-Type": TYPES[ext] || "application/octet-stream" };
    if (target.includes(path.sep + "earth" + path.sep) && ext !== ".html") headers["Cache-Control"] = "public, max-age=604800";
    if (target.includes(path.sep + "eclipse" + path.sep) && ext !== ".html") headers["Cache-Control"] = "public, max-age=604800";
    if (target.includes(path.sep + "currents" + path.sep) && ext !== ".html") headers["Cache-Control"] = "public, max-age=86400";
    res.writeHead(200, headers);
    res.end(data);
  });
}).listen(PORT, () => console.log(`Listening on ${PORT}`));
