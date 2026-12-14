"""Build yesterday's (UTC) data layers for the Earth globe.

Outputs (in OUT, default ./out):
  catlas.webp    clouds, 24 hourly frames (NOAA GMGSI longwave IR composite)
  pratlas.webp   rain/snow/freezing rate, 24 hourly frames (NOAA GFS 0.25 deg)
  windatlas.webp 10 m wind, 24 hourly frames (NOAA GFS 0.25 deg)
  curatlas.webp  ocean surface currents, 30 daily frames ending on the day (HYCOM ESPC-D-V02)
  cryo2.png      sea-ice concentration (NSIDC Sea Ice Index v4) + snow (NOAA IMS 4 km)
  meta.json      date, Kp index (GFZ Potsdam) and the currents' dates

Usage: python daily.py [YYYY-MM-DD]
"""
import datetime as dt, gzip, io, json, os, re, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
import numpy as np, cv2

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get('OUT', os.path.join(HERE, 'out'))
TMP = os.environ.get('TMP_DIR', os.path.join(HERE, 'tmp'))
os.makedirs(OUT, exist_ok=True); os.makedirs(TMP, exist_ok=True)
DAY = dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else dt.datetime.utcnow().date() - dt.timedelta(days=1)
UA = {'User-Agent': 'earth-globe-daily/1.0 (byronfkingii.com)'}


def get(url, dst=None, tries=4, timeout=300):
    for k in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                data = r.read()
            if dst:
                open(dst, 'wb').write(data)
            return data
        except Exception as e:
            if k == tries - 1:
                raise RuntimeError(f'{url}: {e}')
            time.sleep(5 * (k + 1))


def atlas(frames, w, h, cols, rows):
    """Pack frames (n,h,w,c) into a cols x rows grid, frame i at column i%cols, row i//cols."""
    c = frames.shape[-1]
    a = np.zeros((rows * h, cols * w, c), np.uint8)
    for i, f in enumerate(frames):
        a[(i // cols) * h:(i // cols + 1) * h, (i % cols) * w:(i % cols + 1) * w] = f
    return a


def save_webp(path, rgb_or_rgba):
    a = rgb_or_rgba
    a = cv2.cvtColor(a, cv2.COLOR_RGBA2BGRA if a.shape[-1] == 4 else cv2.COLOR_RGB2BGR)
    cv2.imwrite(path, a, [cv2.IMWRITE_WEBP_QUALITY, 101])


def regrid_latlon(lat, lon, W, H):
    """Remap indices from a regular lat/lon grid (any order, lon 0..360 or -180..180) to W x H equirect."""
    glat = 90 - (np.arange(H) + 0.5) * 180 / H
    glon = -180 + (np.arange(W) + 0.5) * 360 / W
    lat = np.asarray(lat, np.float64); lon = np.asarray(lon, np.float64)
    ri = np.interp(glat, lat, np.arange(len(lat))) if lat[0] < lat[-1] else np.interp(glat, lat[::-1], np.arange(len(lat))[::-1])
    lon0, dlon = lon[0], lon[1] - lon[0]
    ci = (((glon - lon0) % 360) / dlon)
    return np.meshgrid(ci.astype(np.float32), ri.astype(np.float32)), glat, glon


# ----------------------------------------------------------------- clouds (GMGSI)
def wblur(a, sig):
    """Gaussian blur that wraps around in longitude (columns), so 180 W and 180 E match."""
    p = int(4 * sig) + 2
    return cv2.GaussianBlur(np.pad(a, ((0, 0), (p, p)), mode='wrap'), (0, 0), sig)[:, p:-p]


def clouds():
    import netCDF4 as nc
    W, H = 1024, 512
    base = 'https://noaa-gmgsi-pds.s3.amazonaws.com'
    files = []
    for hh in range(24):
        pre = f'GMGSI_LW/{DAY:%Y/%m/%d}/{hh:02d}/'
        xml = get(f'{base}/?list-type=2&prefix={pre}').decode()
        keys = re.findall(r'<Key>([^<]+\.nc)</Key>', xml)
        if not keys:
            raise RuntimeError('no GMGSI file for hour %d' % hh)
        dst = os.path.join(TMP, f'gm_{hh:02d}.nc')
        if not os.path.exists(dst):
            get(f'{base}/{keys[0]}', dst)
        files.append(dst)
    d0 = nc.Dataset(files[0]); lat = d0['lat'][:, 2500].astype(np.float64); lon = d0['lon'][1500, :].astype(np.float64)
    lonu = np.degrees(np.unwrap(np.radians(lon)))
    lonu = np.concatenate([lonu[-8:] - 360, lonu, lonu[:8] + 360])     # wrap the source grid at the date line
    glat = 90 - (np.arange(H) + 0.5) * 180 / H; glon = -180 + (np.arange(W) + 0.5) * 360 / W
    ri = np.interp(-glat, -lat, np.arange(len(lat)), left=-1, right=-1)
    gl2 = np.where(glon < lonu[8], glon + 360, glon); ci = np.interp(gl2, lonu, np.arange(len(lonu)))
    MX, MY = np.meshgrid(ci.astype(np.float32), ri.astype(np.float32))
    F = []
    for f in files:
        z = np.nan_to_num(nc.Dataset(f)['data'][0].filled(np.nan).astype(np.float32), nan=0)
        z = np.concatenate([z[:, -8:], z, z[:, :8]], 1)
        z = cv2.GaussianBlur(z, (0, 0), 2.0)
        g = cv2.remap(z, MX, MY, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0); g[ri < 0] = 0
        F.append(g)
    F = np.stack(F); valid = (F > 0).all(0)
    hrs = np.arange(24, dtype=np.float32)
    loc = (hrs[:, None] + glon[None, :] / 15.0) % 24
    day = (loc >= 7) & (loc < 19)
    Fd = np.where(day[:, None, :], F, np.nan); Fn = np.where(~day[:, None, :], F, np.nan)
    cd = wblur(np.nan_to_num(np.nanpercentile(Fd, 5, axis=0)), 3)
    cn = wblur(np.nan_to_num(np.nanpercentile(Fn, 5, axis=0)), 3)
    wd = np.clip(0.5 + 0.75 * np.cos((loc - 13) / 24 * 2 * np.pi), 0, 1)
    ref = wd[:, None, :] * cd[None] + (1 - wd[:, None, :]) * cn[None]
    S = np.clip(F - ref - 0.25 * np.abs(cd - cn)[None], 0, None) * valid[None]
    S *= np.clip((70 - np.abs(glat)) / 6, 0, 1)[None, :, None]
    # threshold giving 62% area cover between 60S and 60N (as in the original build)
    wm = (np.cos(np.radians(glat)) * (np.abs(glat) < 60))[None, :, None] * np.ones((1, 1, W))
    sel = np.broadcast_to(wm > 0, S.shape); vals = S[sel]; ww = np.broadcast_to(wm, S.shape)[sel]
    o = np.argsort(vals); cw = np.cumsum(ww[o]) / ww.sum(); t0 = float(vals[o][np.searchsorted(cw, 1 - 0.62)])
    S = np.clip(S - t0 + 8, 0, None) * (S > t0)
    R = np.clip(S / 176.0 * 255, 0, 255).astype(np.uint8)
    save_webp(os.path.join(OUT, 'catlas.webp'), atlas(np.repeat(R[..., None], 3, -1), W, H, 4, 6))
    print('clouds ok', flush=True)


# ----------------------------------------------------------------- GFS: precipitation + wind
def gfs():
    import pygrib
    D = f'{DAY:%Y%m%d}'
    def fetch(cf):
        c, f = cf
        dst = os.path.join(TMP, f'gfs_{c:02d}_{f:03d}.grb2')
        if not os.path.exists(dst) or os.path.getsize(dst) < 1000:
            url = ('https://nomads.ncep.noaa.gov/cgi-bin/filter_gfs_0p25_1hr.pl?dir=%2Fgfs.' + D + f'%2F{c:02d}%2Fatmos'
                   f'&file=gfs.t{c:02d}z.pgrb2.0p25.f{f:03d}&var_PRATE=on&var_CSNOW=on&var_CFRZR=on&var_UGRD=on&var_VGRD=on'
                   '&lev_surface=on&lev_10_m_above_ground=on')
            get(url, dst)
        return dst
    jobs = [(c, f) for c in (0, 6, 12, 18) for f in range(7)]
    with ThreadPoolExecutor(3) as ex:
        paths = dict(zip(jobs, ex.map(fetch, jobs)))
    def read(p):
        out = {}
        for m in pygrib.open(p):
            k = {'prate': 'prate', 'csnow': 'csnow', 'cfrzr': 'cfrzr', '10u': 'u', '10v': 'v', 'u': 'u', 'v': 'v'}.get(m.shortName)
            if k and (k not in ('u', 'v') or m.level == 10 or m.typeOfLevel == 'heightAboveGround'):
                out[k] = m.values.astype(np.float32)
                lat, lon = m.latlons(); out['lat'] = lat[:, 0]; out['lon'] = lon[0]
        return out
    G = {k: read(p) for k, p in paths.items()}
    lat, lon = G[(0, 0)]['lat'], G[(0, 0)]['lon']
    # precipitation: hourly mean rate for hour H..H+1 from the 6-hour running averages
    Wp, Hp = 1024, 512
    (mx, my), _, _ = regrid_latlon(lat, lon, Wp, Hp)
    def rg(a, mx=mx, my=my):
        a = np.concatenate([a, a[:, :2]], 1)
        return cv2.remap(a, mx, my, cv2.INTER_LINEAR)
    frames = []
    for H in range(24):
        c = 6 * (H // 6); f = H - c + 1
        pf = G[(c, f)].get('prate'); pp = G[(c, f - 1)].get('prate') if f > 1 else None
        rate = pf * f - (pp * (f - 1) if pp is not None else 0)
        rate = np.clip(rate, 0, None) * 3600.0          # kg m-2 s-1 -> mm/h
        sn = G[(c, f)].get('csnow', np.zeros_like(rate)); fz = G[(c, f)].get('cfrzr', np.zeros_like(rate))
        R = np.sqrt(np.clip(rg(rate) / 25.0, 0, 1)); S_ = np.clip(rg(sn), 0, 1); F_ = np.clip(rg(fz), 0, 1)
        frames.append(np.dstack([R * 255, S_ * 255, F_ * 255]).round().astype(np.uint8))
    save_webp(os.path.join(OUT, 'pratlas.webp'), atlas(np.stack(frames), Wp, Hp, 4, 6))
    # wind: instantaneous 10 m wind at each hour
    Ww, Hw = 512, 256
    (mx, my), _, _ = regrid_latlon(lat, lon, Ww, Hw)
    frames = []
    for H in range(24):
        c = 6 * (H // 6); f = H - c
        g = G[(c, f)]
        U = cv2.GaussianBlur(rg(g['u'], mx, my), (0, 0), 0.7); V = cv2.GaussianBlur(rg(g['v'], mx, my), (0, 0), 0.7)
        enc = lambda a: np.clip(a / 64 + 0.5, 0, 1) * 255
        frames.append(np.dstack([enc(U), enc(V), np.zeros_like(U)]).round().astype(np.uint8))
    save_webp(os.path.join(OUT, 'windatlas.webp'), atlas(np.stack(frames), Ww, Hw, 4, 6))
    print('gfs ok', flush=True)


# ----------------------------------------------------------------- ocean currents (HYCOM)
def lic(u, v, W, H, seed):
    cs = np.maximum(np.cos(np.radians(90 - (np.arange(H) + 0.5) * 180 / H)), 0.15)[:, None]
    dx = u / cs; dy = -v; n = np.hypot(dx, dy) + 1e-9; dx /= n; dy /= n
    rng = np.random.default_rng(seed)
    nz = 0.6 * cv2.GaussianBlur(rng.random((H, W)).astype(np.float32), (0, 0), 1.0) + 0.4 * rng.random((H, W)).astype(np.float32)
    X, Y = np.meshgrid(np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32))
    acc = nz.copy(); ws = 1.0
    for sg in (1, -1):
        px, py = X.copy(), Y.copy()
        for s in range(1, 20):
            ddx = cv2.remap(dx, px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
            ddy = cv2.remap(dy, px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
            px = ((px + sg * ddx) % W).astype(np.float32); py = np.clip(py + sg * ddy, 0, H - 1).astype(np.float32); w = 1 - s / 20
            acc += w * cv2.remap(nz, px, py, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP); ws += w
    l = acc / ws; l = (l - l.mean()) / (1.5 * l.std()); return np.clip(l, -1, 1)


def currents():
    import netCDF4 as nc
    W, H = 1024, 512
    days = [DAY - dt.timedelta(days=29 - i) for i in range(30)]
    def fetch(d):
        dst = os.path.join(TMP, f'hy_{d:%Y%m%d}.nc')
        if not os.path.exists(dst) or os.path.getsize(dst) < 100000:
            get(f'https://ncss.hycom.org/thredds/ncss/grid/ESPC-D-V02/ice/{d.year}?var=ssu&var=ssv&horizStride=3'
                f'&time={d:%Y-%m-%d}T12:00:00Z&accept=netcdf4', dst, timeout=600)
        return dst
    with ThreadPoolExecutor(3) as ex:
        paths = list(ex.map(fetch, days))
    d0 = nc.Dataset(paths[0]); lat = d0['lat'][:]; lon = d0['lon'][:]
    (mx, my), glat, _ = regrid_latlon(lat, lon, W, H)
    okr = (glat >= lat.min()) & (glat <= lat.max())
    def rs(A):
        m = np.isfinite(A).astype(np.float32); a = np.nan_to_num(A)
        a = np.concatenate([a, a[:, :2]], 1); m = np.concatenate([m, m[:, :2]], 1)
        num = cv2.remap(a, mx, my, cv2.INTER_LINEAR); den = cv2.remap(m, mx, my, cv2.INTER_LINEAR)
        o = np.where(den > 0.3, num / np.maximum(den, 1e-6), np.nan); o[~okr] = np.nan; return o
    def fill(A, s=3):
        m = np.isfinite(A).astype(np.float32); a = np.nan_to_num(A)
        return np.where(np.isfinite(A), A, cv2.GaussianBlur(a, (0, 0), s) / np.maximum(cv2.GaussianBlur(m, (0, 0), s), 1e-3))
    frames = []
    for i, p in enumerate(paths):
        d = nc.Dataset(p)
        U = np.ma.filled(d['ssu'][0], np.nan).astype(np.float32); V = np.ma.filled(d['ssv'][0], np.nan).astype(np.float32)
        U[np.abs(U) > 10] = np.nan; V[np.abs(V) > 10] = np.nan
        u = fill(fill(rs(U))); v = fill(fill(rs(V)))
        u = np.nan_to_num(cv2.GaussianBlur(u, (0, 0), 0.8)); v = np.nan_to_num(cv2.GaussianBlur(v, (0, 0), 0.8))
        sp = np.hypot(u, v); l = lic(u, v, W, H, 1000 + i)
        frames.append(np.dstack([np.clip(u / 4 + 0.5, 0, 1) * 255, np.clip(v / 4 + 0.5, 0, 1) * 255,
                                 np.clip(sp / 2, 0, 1) * 255, np.clip(0.5 + 0.5 * l, 0, 1) * 255]).round().astype(np.uint8))
        print('currents', days[i], flush=True)
    frames += [frames[-1]] * 2   # pad to 32 cells (4 x 8)
    save_webp(os.path.join(OUT, 'curatlas.webp'), atlas(np.stack(frames), W, H, 4, 8))
    return [d.isoformat() for d in days]


# ----------------------------------------------------------------- snow (IMS) + sea ice (NSIDC)
def cryo():
    import rasterio
    from pyproj import Transformer
    TW, TH = 3600, 1800
    lat = 90 - (np.arange(TH) + 0.5) / 10; lon = -180 + (np.arange(TW) + 0.5) / 10
    LO, LA = np.meshgrid(lon, lat)
    # IMS 4 km: analysis at 00 UTC of the next day describes the end of DAY
    ims = None
    for dd in (DAY + dt.timedelta(days=1), DAY):
        doy = dd.timetuple().tm_yday
        try:
            raw = gzip.decompress(get(f'https://noaadata.apps.nsidc.org/NOAA/G02156/4km/{dd.year}/ims{dd.year}{doy:03d}_00UTC_4km_v1.3.asc.gz')).decode().splitlines()
            rows = [l.strip() for l in raw if len(l.strip()) >= 6000 and set(l.strip()) <= set('01234')]
            ims = np.array([np.frombuffer(r[:6144].encode(), np.uint8) - 48 for r in rows], np.uint8)
            break
        except Exception as e:
            print('ims', dd, e)
    snowf = np.zeros((TH, TW), np.float32); icef = np.zeros((TH, TW), np.float32)
    if ims is not None:
        t = Transformer.from_crs('EPSG:4326', '+proj=stere +lat_0=90 +lat_ts=60 +lon_0=-80 +x_0=0 +y_0=0 +ellps=WGS84 +units=m', always_xy=True)
        m = LA > 0
        x, y = t.transform(LO[m], LA[m])
        c = np.round((x + 12288000) / 4000 - 0.5).astype(int); r = np.round((y + 12288000) / 4000 - 0.5).astype(int)
        ok = (c >= 0) & (c < 6144) & (r >= 0) & (r < 6144)
        v = np.zeros(m.sum(), np.uint8); v[ok] = ims[np.clip(r[ok], 0, 6143), np.clip(c[ok], 0, 6143)]
        sf = np.zeros(m.sum(), np.float32); sf[v == 4] = 1; snowf[m] = sf
        lf = np.zeros(m.sum(), np.float32); lf[v == 3] = 1; icef[m] = lf
    def conc(hemi, epsg):
        for dd in (DAY, DAY - dt.timedelta(days=1), DAY - dt.timedelta(days=2)):
            url = (f'https://noaadata.apps.nsidc.org/NOAA/G02135/{"north" if hemi == "N" else "south"}/daily/geotiff/'
                   f'{dd.year}/{dd:%m_%b}/{hemi}_{dd:%Y%m%d}_concentration_v4.0.tif')
            try:
                data = get(url, tries=2)
                break
            except Exception as e:
                print('seaice', url, e); data = None
        out = np.zeros(LA.shape, np.float32)
        if data is None:
            return out
        with rasterio.MemoryFile(data) as mf, mf.open() as rr:
            a = rr.read(1).astype(np.float32); inv = ~rr.transform
        t = Transformer.from_crs('EPSG:4326', epsg, always_xy=True)
        m = (LA > 30) if hemi == 'N' else (LA < -38)
        x, y = t.transform(LO[m], LA[m]); cc, rw = inv * (x, y)
        cc = np.floor(cc).astype(int); rw = np.floor(rw).astype(int)
        good = (cc >= 0) & (cc < a.shape[1]) & (rw >= 0) & (rw < a.shape[0])
        vv = a[np.clip(rw, 0, a.shape[0] - 1), np.clip(cc, 0, a.shape[1] - 1)]
        vals = np.zeros(m.sum(), np.float32)
        vals[good] = np.where(vv[good] <= 1000, vv[good] / 10, np.where(vv[good] == 2510, 100, 0))
        out[m] = vals; return out
    ci = np.maximum(conc('N', 'EPSG:3411'), conc('S', 'EPSG:3412'))
    ci = cv2.GaussianBlur(ci, (0, 0), 1.2); ci = np.maximum(ci, icef * 90)
    perm = cv2.imread(os.path.join(HERE, 'static', 'perm_ice.png'), cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255
    snowall = cv2.GaussianBlur(np.clip(np.maximum(snowf, perm), 0, 1), (0, 0), 0.8)
    img = np.dstack([np.clip(ci / 100 * 255, 0, 255), np.clip(snowall * 255, 0, 255), np.clip(perm * 255, 0, 255)]).astype(np.uint8)
    cv2.imwrite(os.path.join(OUT, 'cryo2.png'), cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    print('cryo ok', flush=True)


def kp():
    j = json.loads(get(f'https://kp.gfz.de/app/json/?start={DAY}T00:00:00Z&end={DAY}T23:59:59Z&index=Kp'))
    k = [float(x) for x in j.get('Kp', [])]
    return (k + [k[-1] if k else 2.0] * 8)[:8]


if __name__ == '__main__':
    only = os.environ.get('ONLY', '').split(',') if os.environ.get('ONLY') else None
    meta_path = os.path.join(OUT, 'meta.json')
    meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
    meta.update({'date': DAY.isoformat(), 'built': dt.datetime.utcnow().strftime('%Y-%m-%dT%H:%MZ')})
    steps = {'clouds': clouds, 'gfs': gfs, 'cryo': cryo}
    for name, fn in steps.items():
        if only and name not in only:
            continue
        fn()
    if not only or 'currents' in only:
        meta['currents'] = currents()
    meta['kp'] = kp()
    json.dump(meta, open(meta_path, 'w'))
    print('done', DAY, flush=True)
