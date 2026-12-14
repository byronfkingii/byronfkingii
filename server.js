const http = require("http");
const fs = require("fs");
const path = require("path");

const PORT = process.env.PORT || 10000;
const ROOT = path.join(__dirname, "public");
const TYPES = { ".html": "text/html; charset=utf-8", ".css": "text/css", ".js": "text/javascript",
  ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".json": "application/json",
  ".webp": "image/webp" };

// The globe's daily data (yesterday's clouds, rain and snow, wind, currents, snow and sea ice) is rebuilt
// every morning by .github/workflows/earth-daily.yml and published to the "earth-data" branch.
// Requests for /earth/data/<file> are served from that branch and kept in memory for an hour.
const DATA_URL = process.env.EARTH_DATA_URL || "https://raw.githubusercontent.com/byronfkingii/byronfkingii/earth-data/";
const DATA_FILES = new Set(["meta.json", "catlas.webp", "pratlas.webp", "windatlas.webp", "curatlas.webp", "cryo2.png"]);
const cache = new Map();   // name -> { at, body, type }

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

http.createServer((req, res) => {
  let urlPath;
  try { urlPath = decodeURIComponent(req.url.split("?")[0]); } catch (e) { res.writeHead(400); return res.end("Bad request"); }
  if (urlPath.startsWith("/earth/data/")) return serveData(urlPath.slice("/earth/data/".length), res);
  if (urlPath === "/earth") { res.writeHead(301, { Location: "/earth/" }); return res.end(); }
  if (urlPath.endsWith("/")) urlPath += "index.html";
  const file = path.normalize(path.join(ROOT, urlPath));
  if (!file.startsWith(ROOT)) { res.writeHead(403); return res.end("Forbidden"); }
  let target = file;
  try { if (fs.statSync(target).isDirectory()) target = path.join(target, "index.html"); } catch (e) {}
  fs.readFile(target, (err, data) => {
    if (err) { res.writeHead(404, { "Content-Type": "text/plain" }); return res.end("Not found"); }
    const ext = path.extname(target);
    const headers = { "Content-Type": TYPES[ext] || "application/octet-stream" };
    if (target.includes(path.sep + "earth" + path.sep) && ext !== ".html") headers["Cache-Control"] = "public, max-age=604800";
    res.writeHead(200, headers);
    res.end(data);
  });
}).listen(PORT, () => console.log(`Listening on ${PORT}`));
