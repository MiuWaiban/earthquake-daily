"""每日地震速报：收中国地震台网（CENC）昨日地震记录，生成日报并累积 CSV。

数据源：Wolfx CENC 镜像接口（api.wolfx.jp/cenc_eqlist.json），失败时回退 USGS。
输出：daily/<年>/<月>/<日期>.md、data/quakes.csv，并更新 README。
纯标准库，无第三方依赖。
"""
import csv
import datetime
import io
import json
import pathlib
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent
CST = datetime.timezone(datetime.timedelta(hours=8))
UA = {"User-Agent": "Mozilla/5.0"}


def fetch_wolfx():
    req = urllib.request.Request("https://api.wolfx.jp/cenc_eqlist.json", headers=UA)
    data = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
    quakes = []
    for k, v in data.items():
        if not isinstance(v, dict) or "time" not in v:
            continue
        quakes.append({
            "id": v.get("EventID", k),
            "time": v["time"],
            "location": v.get("location", ""),
            "magnitude": float(v.get("magnitude") or 0),
            "depth": v.get("depth", ""),
            "lat": v.get("latitude", ""),
            "lon": v.get("longitude", ""),
            "source": "CENC",
        })
    return quakes


def fetch_usgs(day):
    start = day.strftime("%F")
    end = (day + datetime.timedelta(days=1)).strftime("%F")
    url = ("https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson"
           f"&starttime={start}&endtime={end}&minlatitude=18&maxlatitude=54"
           "&minlongitude=73&maxlongitude=136&minmagnitude=2.5&orderby=time")
    req = urllib.request.Request(url, headers=UA)
    data = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
    quakes = []
    for f in data.get("features", []):
        p = f["properties"]
        lon, lat, depth = f["geometry"]["coordinates"]
        t = datetime.datetime.fromtimestamp(p["time"] / 1000, CST)
        quakes.append({
            "id": f["id"],
            "time": t.strftime("%Y-%m-%d %H:%M:%S"),
            "location": p.get("place", ""),
            "magnitude": float(p.get("mag") or 0),
            "depth": f"{depth:.0f}",
            "lat": f"{lat:.2f}",
            "lon": f"{lon:.2f}",
            "source": "USGS",
        })
    return quakes


def osm_link(lat, lon):
    return f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=8/{lat}/{lon}"


def main():
    today = datetime.datetime.now(CST).date()
    report_day = today - datetime.timedelta(days=1)
    date_str = report_day.strftime("%F")
    try:
        quakes = fetch_wolfx()
        src = "中国地震台网（CENC）"
        print("wolfx ok", len(quakes))
    except Exception as e:
        print("wolfx failed, fallback USGS:", e)
        quakes = fetch_usgs(report_day)
        src = "USGS（CENC 接口暂不可用时回退）"
    day_quakes = sorted([q for q in quakes if q["time"].startswith(date_str)],
                        key=lambda q: q["time"], reverse=True)
    if not day_quakes and src.startswith("中国"):
        # CENC 当日无记录时用 USGS 复核，避免把「接口没收录」误报成「没地震」
        try:
            usgs = fetch_usgs(report_day)
            if usgs:
                day_quakes = sorted(usgs, key=lambda q: q["time"], reverse=True)
                src = "USGS（CENC 当日无收录记录时复核）"
                quakes = quakes + usgs
        except Exception as e:
            print("USGS recheck failed:", e)
    print(date_str, len(day_quakes), "quakes")

    page = build_page(date_str, day_quakes, src)
    write_page(date_str, page)
    # 首次运行把接口历史一并补进归档与 CSV（之后靠去重自然增量）
    by_date = {}
    for q in quakes:
        by_date.setdefault(q["time"][:10], []).append(q)
    for d, qs in by_date.items():
        p = ROOT / "daily" / d[:4] / d[5:7] / f"{d}.md"
        if d != date_str and not p.exists():
            write_page(d, build_page(d, sorted(qs, key=lambda x: x["time"], reverse=True), src))
    append_csv(quakes)
    update_readme(date_str, page)
    print("done")


def build_page(date_str, day_quakes, src):
    day_quakes = sorted(day_quakes, key=lambda q: q["time"], reverse=True)
    lines = [f"# {date_str} 地震速报\n"]
    if day_quakes:
        mx = max(day_quakes, key=lambda q: q["magnitude"])
        lines.append(f"当日共记录地震 {len(day_quakes)} 次，最大震级 M{mx['magnitude']:.1f}"
                     f"（{mx['time'][11:16]}，{mx['location']}）。\n")
        lines.append("| 时间 | 地点 | 震级 | 深度(km) | 坐标 |")
        lines.append("| --- | --- | --- | --- | --- |")
        for q in day_quakes:
            mark = " 🔴" if q["magnitude"] >= 5 else (" 🟠" if q["magnitude"] >= 4 else "")
            lines.append(f"| {q['time'][11:19]} | {q['location']} | M{q['magnitude']:.1f}{mark} "
                         f"| {q['depth']} | [{q['lat']}, {q['lon']}]({osm_link(q['lat'], q['lon'])}) |")
        lines.append("")
        lines.append("🔴 为 M5.0 以上，🟠 为 M4.0–4.9。坐标链接为 OpenStreetMap 定位。\n")
    else:
        lines.append("当日无地震记录（CENC 与 USGS 均无收录）。\n")
    lines.append(f"数据来源：{src}，每日北京时间 07:37 更新昨日记录。\n")
    return "\n".join(lines)


def write_page(date_str, page):
    out_dir = ROOT / "daily" / date_str[:4] / date_str[5:7]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{date_str}.md").write_text(page, encoding="utf-8")


def append_csv(day_quakes):
    path = ROOT / "data" / "quakes.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    seen = set()
    if path.exists():
        with path.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                seen.add(row["id"])
    new = [q for q in day_quakes if q["id"] not in seen]
    if not new:
        return
    write_header = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if write_header:
            w.writerow(["id", "time", "location", "magnitude", "depth_km", "lat", "lon", "source"])
        for q in sorted(new, key=lambda x: x["time"]):
            w.writerow([q["id"], q["time"], q["location"], q["magnitude"], q["depth"], q["lat"], q["lon"], q["source"]])
    print(f"csv appended {len(new)}")


def update_readme(date_str, page):
    readme = ROOT / "README.md"
    text = readme.read_text(encoding="utf-8") if readme.exists() else ""
    body = "\n".join(page.splitlines()[1:]).strip()
    today_block = f"## 昨日速报 · {date_str}\n\n{body}\n"
    ms, me = "<!-- TODAY -->", "<!-- /TODAY -->"
    if ms in text:
        pre, rest = text.split(ms, 1)
        _, post = rest.split(me, 1)
        text = pre + ms + "\n" + today_block + me + post
    else:
        text = text.rstrip() + "\n\n" + ms + "\n" + today_block + me + "\n"
    as_, ae = "<!-- ARCHIVE -->", "<!-- /ARCHIVE -->"
    entries = sorted(ROOT.glob("daily/*/*/*.md"), reverse=True)
    lines, cur = [], None
    for e in entries:
        d = e.stem
        if d[:7] != cur:
            lines.append(f"\n### {d[:7]}\n")
            cur = d[:7]
        lines.append(f"- [{d}]({e.relative_to(ROOT).as_posix()})")
    arch = as_ + "\n" + "\n".join(lines) + "\n" + ae
    if as_ in text:
        pre, rest = text.split(as_, 1)
        _, post = rest.split(ae, 1)
        text = pre + arch + post
    else:
        text = text.rstrip() + "\n\n## 归档\n\n" + arch + "\n"
    readme.write_text(text, encoding="utf-8")
    print("README updated")


if __name__ == "__main__":
    main()
