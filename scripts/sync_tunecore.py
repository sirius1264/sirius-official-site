#!/usr/bin/env python3
"""
TuneCore のアーティストページを毎日チェックし、新曲があれば
data/tracks.json とジャケット画像、index.html の該当箇所を自動更新するスクリプト。

TuneCore の公開APIは存在しないため、アーティストページに埋め込まれた
Next.js のデータ(<script id="__NEXT_DATA__"> のJSON)を読み取っている。
曲名・配信日・ジャケットはJSON上で「リリース1件のオブジェクト」にまとまっているため、
そのオブジェクトの値だけを使う(文字位置の近さで推測しない)。JSONが読めない場合に限り、
従来の正規表現による推測(scrape_current_tracks_regex)に切り替える。
TuneCore側のサイト実装が変わると動かなくなる可能性がある(非公式スクレイピング)。
"""

import json
import re
import sys
import urllib.request
from datetime import date, datetime, timezone, timedelta
from pathlib import Path

ARTIST_URL = "https://www.tunecore.co.jp/artists?id=666152"
# アーティスト自身の表示名。ページ末尾のアーティスト情報オブジェクトにも
# "nameJa":"Sirius" という形で同じキーが使われており、正規表現による予備の推測
# (scrape_current_tracks_regex)では、新曲の曲名がまだ未登録の時に誤ってこの値を
# 拾ってしまうことがある(実際に発生した不具合)。予備経路では、抽出結果がこの名前と
# 一致した場合は取得失敗とみなしてスキップする。
ARTIST_NAME = "Sirius"
# 配信日がこの日数より前の曲は、ジャケットの再確認(refresh_recent_jackets)の対象外にする。
JACKET_REFRESH_DAYS = 14
ROOT = Path(__file__).resolve().parent.parent
TRACKS_JSON = ROOT / "data" / "tracks.json"
EXCLUDED_JSON = ROOT / "data" / "excluded_tracks.json"
INDEX_HTML = ROOT / "index.html"
MUSIC_HTML = ROOT / "music.html"
MUSIC_DIR = ROOT / "music"
JACKETS_DIR = ROOT / "images" / "jackets"

TRACKS_START = "<!-- TRACKS:START"
TRACKS_END = "<!-- TRACKS:END -->"
TEASER_START = "<!-- TEASER:START"
TEASER_END = "<!-- TEASER:END -->"
TEASER_COUNT = 4

JST = timezone(timedelta(hours=9))

# Meta広告の計測(js/meta-click.js)は、配信先ボタンがある全曲のページを対象にする。
# 各ページに計測用の目印・告知文・スクリプトを出力する(meta_click_release を参照)。
# 実際に送信されるのは、Meta広告のリンクから開かれた場合だけ(判定は js/meta-click.js)。
# 送信そのもののON/OFFは js/meta-click.js の CONFIG.enabled で切り替える。
# 特定の曲を計測から外したい場合は、その曲の linkco.re のハッシュをここに入れる。
META_CLICK_EXCLUDED: set[str] = set()

META_NOTICE_HTML = (
    '    <p class="track-page-notice" id="metaNotice" hidden>'
    "Meta広告からこのページを開いた場合、配信先ボタンの利用状況をMetaに送信し、"
    "広告効果の測定や配信の改善に利用します。"
    '<a href="../privacy.html#meta">送信する情報・停止方法</a></p>\n'
)
META_SCRIPT_HTML = '<script src="../js/meta-click.js"></script>\n'

NAME_PAT = re.compile(r'"nameJa":"((?:[^"\\]|\\.)*)"')
LINK_PAT = re.compile(r'"linkcore":\{[^}]*?"url":"(https://linkco\.re/[A-Za-z0-9]+)"')
DATE_PAT = re.compile(r'"releaseDate":"(\d{4}-\d{2}-\d{2})"')
ARTWORK_PAT = re.compile(
    # ファイル名が "ite<数字>" のものだけがジャケット本体。"ita<数字>" 等の類似ファイルは
    # 別用途の付随画像であり、これを拾うと無関係な画像になってしまう(実際に発生した不具合)。
    r'https://tcj-image-production\.s3-ap-northeast-1\.amazonaws\.com/[^"]+?/ite\d+\.(?:png|jpg|jpeg)\?[^"]*'
)

# 曲ごとの配信リンクボタン。表示順もここで決まる。
# slug = linkco.re ページ内の /to/{slug}/{数字ID} のサービスキー
SERVICES = [
    {
        "slug": "apple_music",
        "key": "appleMusic",
        "label": "Apple Musicで聴く",
        "css": "apple",
        "icon": '<path d="M17.05 12.5c-.03-2.6 2.13-3.85 2.23-3.92-1.22-1.78-3.11-2.02-3.78-2.05-1.6-.16-3.13.95-3.95.95-.82 0-2.08-.93-3.43-.9-1.76.03-3.4 1.03-4.3 2.6-1.84 3.2-.47 7.92 1.32 10.51.87 1.27 1.92 2.7 3.3 2.65 1.33-.05 1.83-.86 3.43-.86 1.6 0 2.05.86 3.44.83 1.42-.02 2.32-1.29 3.19-2.56.99-1.45 1.4-2.86 1.42-2.93-.03-.02-2.74-1.05-2.77-4.32zM14.6 4.9c.73-.88 1.22-2.1 1.09-3.32-1.05.04-2.33.7-3.08 1.58-.68.78-1.27 2.03-1.11 3.22 1.16.09 2.36-.59 3.1-1.48z"/>',
    },
    {
        "slug": "spotify",
        "key": "spotify",
        "label": "Spotifyで聴く",
        "css": "spotify",
        "icon": '<path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm4.6 14.4a.6.6 0 0 1-.83.2c-2.27-1.39-5.13-1.7-8.5-.93a.6.6 0 1 1-.27-1.17c3.69-.84 6.86-.48 9.4 1.07.29.18.38.55.2.83zm1.22-2.72a.75.75 0 0 1-1.03.25c-2.6-1.6-6.56-2.06-9.63-1.13a.75.75 0 1 1-.44-1.44c3.51-1.06 7.87-.55 10.85 1.29.36.22.47.68.25 1.03zm.1-2.83c-3.12-1.85-8.27-2.02-11.25-1.12a.9.9 0 1 1-.52-1.72c3.42-1.03 9.1-.83 12.68 1.28a.9.9 0 1 1-.91 1.56z"/>',
    },
    {
        "slug": "youtube_music_key",
        "key": "youtubeMusic",
        "label": "YouTube Musicで聴く",
        "css": "youtube",
        "icon": '<path d="M23.5 6.2a3 3 0 0 0-2.1-2.1C19.5 3.5 12 3.5 12 3.5s-7.5 0-9.4.6A3 3 0 0 0 .5 6.2 31.6 31.6 0 0 0 0 12a31.6 31.6 0 0 0 .5 5.8 3 3 0 0 0 2.1 2.1c1.9.6 9.4.6 9.4.6s7.5 0 9.4-.6a3 3 0 0 0 2.1-2.1A31.6 31.6 0 0 0 24 12a31.6 31.6 0 0 0-.5-5.8zM9.6 15.6V8.4l6.3 3.6-6.3 3.6z"/>',
    },
    {
        "slug": "line",
        "key": "lineMusic",
        "label": "LINE MUSICで聴く",
        "css": "line",
        "icon": '<path d="M12 2C6.48 2 2 5.58 2 10c0 3.96 3.58 7.27 8.42 7.9.33.07.77.22.88.5.1.26.07.66.03.92l-.14.86c-.04.26-.2 1 .87.55s5.78-3.4 7.89-5.83C21.3 12.6 22 11.37 22 10c0-4.42-4.48-8-10-8zm-3.6 10.4H6.2a.4.4 0 0 1-.4-.4V7.6a.6.6 0 0 1 1.2 0v3.6h1.4a.6.6 0 0 1 0 1.2zm2.2-.6a.6.6 0 0 1-1.2 0V7.6a.6.6 0 0 1 1.2 0v4.2zm5.4 0a.6.6 0 0 1-1.03.42l-2.17-2.7v2.28a.6.6 0 0 1-1.2 0V7.6a.6.6 0 0 1 1.03-.42l2.17 2.7V7.6a.6.6 0 0 1 1.2 0v4.2zm3.6 0a.6.6 0 0 1-.6.6h-1.8a.4.4 0 0 1-.4-.4V7.6a.6.6 0 0 1 1.2 0v3.6h1a.6.6 0 0 1 .6.6z"/>',
    },
    {
        "slug": "amazon_music_unlimited",
        "key": "amazonMusic",
        "label": "Amazon Musicで聴く",
        "css": "amazon",
        "icon": '<path d="M12 3v10.55A4 4 0 1 0 14 17V7h4V3h-6z"/>',
    },
]


def fetch(url: str) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
            )
        },
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        return res.read()


def nearest_bounded(pos: int, candidates: list[tuple[int, str]], lo: int, hi: int) -> str | None:
    """[lo, hi) の範囲内(=1つ前の曲のlinkcoreから次の曲のlinkcoreの直前まで)に限定して
    posに最も近い候補を返す。範囲を曲の境界(linkcoreの位置)で厳密に区切ることで、
    隣の曲のタイトル・日付・ジャケットを誤って拾わないようにする。"""
    best = None
    best_dist = None
    for cpos, value in candidates:
        if not (lo <= cpos < hi):
            continue
        dist = abs(cpos - pos)
        if best_dist is None or dist < best_dist:
            best_dist = dist
            best = value
    return best


# 曲1件分のJSONブロックが収まる最大文字数の目安(実測での曲間最大距離は約4200文字)。
# 先頭/末尾の曲には「前の曲」「次の曲」のlinkcore位置という境界が無く lo=0 / hi=len(html)
# にフォールバックしてしまうと、境界チェックが実質無効化されてページ冒頭・末尾の無関係な
# データ(アーティスト名など)まで拾ってしまう。実際に新曲第1号のタイトルがアーティスト名
# "Sirius" になってしまう不具合が起きたため、探索範囲をこの上限で必ず打ち切る。
MAX_TRACK_SPAN = 6000


def hash_of(link_url: str) -> str:
    return link_url.split("?")[0].rstrip("/").split("/")[-1]


def unescape_json_fragment(raw: str) -> str:
    """HTML内のJSON文字列断片(\\u0026 等)を実文字に戻す。"""
    return json.loads(f'"{raw}"')


NEXT_DATA_PAT = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)
DATE_FORMAT_PAT = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def iter_releases(node):
    """JSON全体から、リリース(曲)1件分のオブジェクト = linkcore と releaseDate を
    両方持つ dict を再帰的に集める。"""
    if isinstance(node, dict):
        if "linkcore" in node and "releaseDate" in node:
            yield node
        for value in node.values():
            yield from iter_releases(value)
    elif isinstance(node, list):
        for value in node:
            yield from iter_releases(value)


def release_artwork_url(release: dict) -> str | None:
    """リリース自身の image オブジェクトからジャケットURLを取り出す。
    medium(400x400、従来の ite<数字>)を優先し、無ければ large を使う。
    URLに自分のリリースID(/r<ID>/)が含まれない画像(=アーティスト写真など別物)は採用しない。"""
    image = release.get("image") or {}
    release_id = release.get("id")
    for key in ("medium", "large"):
        url = (image.get(key) or {}).get("url")
        if not url:
            continue
        if release_id is not None and f"/r{release_id}/" not in url:
            print(
                f"[warn] {key} image of release {release_id} is not its own artwork ({url.split('?')[0]}), ignoring",
                file=sys.stderr,
            )
            continue
        return url
    return None


def scrape_from_next_data(html: str) -> list[dict] | None:
    """埋め込みJSON(__NEXT_DATA__)を解析して曲一覧を返す。JSONが見つからない・壊れている
    場合は None(=呼び出し側で予備の正規表現に切り替える)。
    曲名・配信日・ジャケットはすべて「そのリリースのオブジェクト」の値だけを使うので、
    隣の曲やアーティスト情報を取り違えることがない。いずれかが未登録(登録直後など)の
    曲は警告を出してスキップし、次回の同期で改めて取得する。"""
    m = NEXT_DATA_PAT.search(html)
    if not m:
        return None
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return None

    seen_hash = set()
    tracks = []
    for release in iter_releases(data):
        link = release.get("linkcore") or {}
        url = link.get("url") or (f"https://linkco.re/{link['hash']}" if link.get("hash") else None)
        if not url:
            continue
        h = link.get("hash") or hash_of(url)
        if h in seen_hash:
            continue
        seen_hash.add(h)

        title = release.get("nameJa") or release.get("nameEn")
        release_date = release.get("releaseDate")
        artwork = release_artwork_url(release)

        if not title or not DATE_FORMAT_PAT.match(str(release_date or "")) or not artwork:
            print(
                f"[warn] incomplete data for {url}, skipping "
                f"(title={title}, date={release_date}, artwork={bool(artwork)}) — will retry next run",
                file=sys.stderr,
            )
            continue

        tracks.append(
            {
                "hash": h,
                "title": title,
                "releaseDate": release_date,
                "linkUrl": f"{url}?lang=ja",
                "artworkUrl": artwork,
            }
        )
    return tracks


def scrape_current_tracks(html: str) -> list[dict]:
    tracks = scrape_from_next_data(html)
    if tracks is not None:
        return tracks
    print(
        "[warn] __NEXT_DATA__ JSON not found or unreadable; falling back to regex-based scraping "
        "(less reliable, TuneCore page structure may have changed)",
        file=sys.stderr,
    )
    return scrape_current_tracks_regex(html)


def scrape_current_tracks_regex(html: str) -> list[dict]:
    """予備経路。JSONが読めない時だけ使う、文字位置の近さによる推測。"""
    names = [(m.start(), unescape_json_fragment(m.group(1))) for m in NAME_PAT.finditer(html)]
    dates = [(m.start(), m.group(1)) for m in DATE_PAT.finditer(html)]
    artworks = [
        (m.start(), unescape_json_fragment(m.group(0))) for m in ARTWORK_PAT.finditer(html)
    ]

    link_matches = list(LINK_PAT.finditer(html))
    link_positions = [m.start() for m in link_matches]

    seen_hash = set()
    tracks = []
    for i, m in enumerate(link_matches):
        url = m.group(1)
        h = hash_of(url)
        if h in seen_hash:
            continue
        seen_hash.add(h)

        pos = m.start()
        # 曲の境界 = 1つ前の曲のlinkcore位置 〜 次の曲のlinkcore位置の直前。
        # この範囲の外は別の曲のデータなので、たとえ文字上の距離が近くても採用しない。
        # 前後の曲が無い(先頭/末尾)場合も MAX_TRACK_SPAN で範囲を打ち切り、
        # ページ全体まで境界が緩んでしまわないようにする。
        lo = link_positions[i - 1] if i > 0 else max(0, pos - MAX_TRACK_SPAN)
        hi = link_positions[i + 1] if i + 1 < len(link_positions) else min(len(html), pos + MAX_TRACK_SPAN)

        title = nearest_bounded(pos, names, lo, hi)
        release_date = nearest_bounded(pos, dates, lo, hi)
        artwork = nearest_bounded(pos, artworks, lo, hi)

        if not title or not release_date or not artwork:
            print(f"[warn] incomplete data for {url}, skipping (title={title}, date={release_date}, artwork={bool(artwork)})", file=sys.stderr)
            continue

        if title == ARTIST_NAME:
            print(
                f"[warn] title for {url} resolved to the artist name ({ARTIST_NAME!r}) instead of "
                "a song title — TuneCore's data for this track is likely still incomplete, "
                "skipping (will retry next run)",
                file=sys.stderr,
            )
            continue

        tracks.append(
            {
                "hash": h,
                "title": title,
                "releaseDate": release_date,
                "linkUrl": f"{url}?lang=ja",
                "artworkUrl": artwork,
            }
        )
    return tracks


def load_known_tracks() -> list[dict]:
    if TRACKS_JSON.exists():
        return json.loads(TRACKS_JSON.read_text(encoding="utf-8"))
    return []


def load_excluded_hashes() -> set[str]:
    """手動でサイトから外した曲のハッシュ一覧。次回の自動同期で復活させないための除外リスト。"""
    if EXCLUDED_JSON.exists():
        return set(json.loads(EXCLUDED_JSON.read_text(encoding="utf-8")))
    return set()


def known_hashes(known: list[dict]) -> set[str]:
    return {hash_of(t["linkUrl"]) for t in known}


def image_size(data: bytes) -> tuple[int, int] | None:
    """PNG / JPEG のバイト列から (幅, 高さ) を読み取る。判別できなければ None。"""
    if data[:8].startswith(b"\x89PNG") and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:3].startswith(b"\xff\xd8\xff"):
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                i += 2
                continue
            length = int.from_bytes(data[i + 2:i + 4], "big")
            # SOF0〜SOF15(DHT=C4, JPG=C8, DAC=CC を除く)に画像サイズが入っている
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return int.from_bytes(data[i + 7:i + 9], "big"), int.from_bytes(data[i + 5:i + 7], "big")
            i += 2 + length
    return None


def fetch_artwork(url: str, hash_: str) -> tuple[bytes, str] | None:
    """ジャケット画像を取得して検証し、(バイト列, 拡張子) を返す。
    ジャケットは必ず正方形。正方形でない画像(アーティスト写真など、実際に取り違えた例がある)や
    画像として壊れているものは採用せず None を返す(呼び出し側は次回の同期で再試行する)。"""
    try:
        data = fetch(url)
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] failed to download artwork for {hash_}: {exc}", file=sys.stderr)
        return None

    is_png = data[:8].startswith(b"\x89PNG")
    is_jpeg = data[:3].startswith(b"\xff\xd8\xff")
    if len(data) < 2000 or not (is_png or is_jpeg):
        print(f"[warn] downloaded artwork for {hash_} doesn't look like an image, skipping", file=sys.stderr)
        return None

    size = image_size(data)
    if not size or min(size) < 200 or abs(size[0] - size[1]) > max(size) * 0.02:
        print(
            f"[warn] downloaded artwork for {hash_} is not a square cover (size={size}), skipping",
            file=sys.stderr,
        )
        return None

    return data, ".png" if is_png else ".jpg"


def download_artwork(url: str, hash_: str) -> str | None:
    fetched = fetch_artwork(url, hash_)
    if not fetched:
        return None
    data, ext = fetched

    JACKETS_DIR.mkdir(parents=True, exist_ok=True)
    dest = JACKETS_DIR / f"{hash_}{ext}"
    dest.write_bytes(data)
    return f"images/jackets/{dest.name}"


def refresh_recent_jackets(known: list[dict], scraped: list[dict]) -> bool:
    """配信日が直近(JACKET_REFRESH_DAYS日以内)〜配信予定の曲は、TuneCore側のジャケットを
    毎回取得し直し、保存済みの画像と内容が違えば差し替える。
    登録直後は本物のジャケットがまだ用意されておらず、後から差し替わることがあるため
    (一度取り込んだ画像を二度と更新しないと、暫定・誤りの画像が残り続ける)。
    TuneCoreの画像URLは毎回変わるが、同じ画像なら内容は同一なので、差分がなければ何もしない。
    1件でも差し替えたら True を返す(呼び出し側でHTMLを再生成する)。"""
    by_hash = {t["hash"]: t for t in scraped}
    cutoff = date.today() - timedelta(days=JACKET_REFRESH_DAYS)
    changed = False
    for track in known:
        if date.fromisoformat(track["releaseDate"]) < cutoff:
            continue
        h = track_hash(track)
        source = by_hash.get(h)
        if not source:
            continue
        fetched = fetch_artwork(source["artworkUrl"], h)
        if not fetched:
            continue
        data, ext = fetched

        current = ROOT / track["jacket"]
        if current.exists() and current.read_bytes() == data:
            continue

        JACKETS_DIR.mkdir(parents=True, exist_ok=True)
        dest = JACKETS_DIR / f"{h}{ext}"
        dest.write_bytes(data)
        if current != dest and current.exists():
            current.unlink()  # 拡張子が変わった場合の旧ファイル
        print(f"Replaced jacket for '{track['title']}': {track['jacket']} -> images/jackets/{dest.name}")
        track["jacket"] = f"images/jackets/{dest.name}"
        changed = True
    return changed


STORE_ID_PAT = {
    s["slug"]: re.compile(rf'to/{re.escape(s["slug"])}/(\d+)') for s in SERVICES
}


def fetch_service_links(link_url: str) -> dict[str, str]:
    """曲の linkco.re ページから、各配信サービスへの直リンク(TuneCoreのリダイレクトURL)を取得する。
    JSで描画される部分ではなく静的HTMLに直接埋め込まれているため通常のHTTP取得で読み取れる。"""
    try:
        html = fetch(link_url).decode("utf-8", errors="replace")
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] failed to fetch linkco.re page {link_url}: {exc}", file=sys.stderr)
        return {}

    links: dict[str, str] = {}
    for service in SERVICES:
        m = STORE_ID_PAT[service["slug"]].search(html)
        if m:
            links[service["key"]] = f"https://www.tunecore.co.jp/to/{service['slug']}/{m.group(1)}"
    return links


def ensure_service_links(tracks: list[dict]) -> bool:
    """serviceLinks が全サービス分揃っていない曲があれば linkco.re から取得し直す。
    配信直後は一部サービスしかリンクが無いことがあるため、揃うまで毎回再取得を試みる。
    1件でも更新したら True を返す。"""
    changed = False
    for t in tracks:
        existing = t.get("serviceLinks") or {}
        if len(existing) >= len(SERVICES):
            continue
        print(f"Fetching service links for '{t['title']}' ...")
        links = fetch_service_links(t["linkUrl"])
        if links and links != existing:
            t["serviceLinks"] = links
            changed = True
        elif not links:
            print(f"[warn] no service links found for '{t['title']}'", file=sys.stderr)
    return changed


def track_hash(track: dict) -> str:
    return hash_of(track["linkUrl"])


def escape_html(text: str) -> str:
    return text.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def format_meta(track: dict) -> str:
    d = date.fromisoformat(track["releaseDate"])
    meta = d.strftime("%Y.%m.%d")
    if d > date.today():
        meta += " 配信予定"
    return meta


def render_track_li(track: dict, is_new: bool) -> str:
    """楽曲一覧(トップのティーザー・music.html)用の<li>。曲ごとの自前ページにリンクする。"""
    cls = "track-card is-new" if is_new else "track-card"
    title_escaped = escape_html(track["title"])
    href = f'music/{track_hash(track)}.html'

    return (
        f'        <li class="{cls}">\n'
        f'          <a href="{href}">\n'
        f'            <div class="track-art"><img src="{track["jacket"]}" alt="{title_escaped} ジャケット" loading="lazy"></div>\n'
        f'            <div class="track-info">\n'
        f'              <span class="track-name">{track["title"]}</span>\n'
        f'              <span class="track-meta">{format_meta(track)}</span>\n'
        f"            </div>\n"
        f"          </a>\n"
        f"        </li>"
    )


def replace_marker_block(html: str, start: str, end: str, inner: str) -> str:
    block = f"{start} (このコメントの間は scripts/sync_tunecore.py が自動生成します。手動で編集しても次回の自動更新で上書きされます) -->\n{inner}\n        {end}"
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
    if not pattern.search(html):
        raise RuntimeError(f"marker {start} ... {end} not found")
    return pattern.sub(block, html)


def update_index_html(tracks: list[dict]) -> None:
    html = INDEX_HTML.read_text(encoding="utf-8")

    ordered = sorted(tracks, key=lambda t: t["releaseDate"], reverse=True)
    latest = ordered[0]
    teaser = ordered[:TEASER_COUNT]

    lis = "\n".join(render_track_li(t, is_new=(t is latest)) for t in teaser)
    html = replace_marker_block(html, TEASER_START, TEASER_END, lis)

    d = date.fromisoformat(latest["releaseDate"])
    release_date_label = d.strftime("%Y.%m.%d") + " Release"
    html = re.sub(r'(<h2 class="release-title">)[^<]*(</h2>)', rf"\g<1>{latest['title']}\g<2>", html)
    html = re.sub(r'(<p class="release-date">)[^<]*(</p>)', rf"\g<1>{release_date_label}\g<2>", html)
    target_iso = f"{latest['releaseDate']}T00:00:00+09:00"
    html = re.sub(r'(data-target=")[^"]*(")', rf"\g<1>{target_iso}\g<2>", html)
    title_escaped = escape_html(latest["title"])
    html = re.sub(
        r'<img src="[^"]*" alt="[^"]*" class="release-art" id="releaseArt">',
        f'<img src="{latest["jacket"]}" alt="{title_escaped} ジャケット" class="release-art" id="releaseArt">',
        html,
    )

    INDEX_HTML.write_text(html, encoding="utf-8")


def update_music_html(tracks: list[dict]) -> None:
    html = MUSIC_HTML.read_text(encoding="utf-8")
    ordered = sorted(tracks, key=lambda t: t["releaseDate"], reverse=True)
    latest = ordered[0]
    lis = "\n".join(render_track_li(t, is_new=(t is latest)) for t in ordered)
    html = replace_marker_block(html, TRACKS_START, TRACKS_END, lis)
    MUSIC_HTML.write_text(html, encoding="utf-8")


TRACK_PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} | Sirius Official Site</title>
<meta name="description" content="Sirius「{title}」の配信ページ。Spotify・Apple Music・YouTube Musicなど各配信サービスはこちらから。">
<link rel="stylesheet" href="../css/style.css">

<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id=G-WNW84195G6"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());

  gtag('config', 'G-WNW84195G6');
</script>

<!-- Metricool tag -->
<script>function loadScript(a){{var b=document.getElementsByTagName("head")[0],c=document.createElement("script");c.type="text/javascript",c.src="https://tracker.metricool.com/resources/be.js",c.onreadystatechange=a,c.onload=a,b.appendChild(c)}}loadScript(function(){{beTracker.t({{hash:"ca4f909e3d5fb7432f37bd0004c44730"}})}});</script>
</head>
<body>

<header class="site-header" id="siteHeader">
  <div class="header-inner">
    <a href="../index.html#top" class="logo">Sirius</a>
  </div>
</header>

<main>
  <section class="track-page-header">
    <div class="section-inner">
      <img src="../{jacket}" alt="{title} ジャケット" class="track-page-art">
      <h1 class="track-page-title">{title}</h1>
      <p class="track-page-artist">Sirius</p>
      <p class="track-page-date">{date_label} Release</p>
    </div>
  </section>

  <div class="track-page-buttons"{meta_attrs}>
{buttons_html}
    <a class="track-page-btn track-page-btn-more" href="{link_url}" target="_blank" rel="noopener">
      その他の配信サービスはこちら
    </a>
{meta_notice}  </div>
</main>

<footer class="site-footer">
  <div class="section-inner footer-inner">
    <p class="footer-logo">Sirius</p>
    <div class="footer-sns">
      <a href="https://www.instagram.com/sirius_mcl" target="_blank" rel="noopener">Instagram</a>
      <a href="https://www.tiktok.com/@mci591" target="_blank" rel="noopener">TikTok</a>
      <a href="https://www.youtube.com/channel/UCcTDaZE5mEKhoSLrzESetUw" target="_blank" rel="noopener">YouTube</a>
    </div>
    <p class="footer-links"><a href="../privacy.html">プライバシー・外部送信について</a></p>
    <p class="footer-copy">&copy; <span id="year"></span> Sirius. All rights reserved.</p>
  </div>
</footer>

<script src="../js/main.js"></script>
{meta_script}</body>
</html>
"""


def render_service_buttons(track: dict) -> str:
    links = track.get("serviceLinks") or {}
    buttons = []
    for service in SERVICES:
        url = links.get(service["key"])
        if not url:
            continue
        buttons.append(
            f'    <a class="track-page-btn track-page-btn-{service["css"]}" href="{url}" target="_blank" rel="noopener">\n'
            f'      <svg class="track-page-btn-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">{service["icon"]}</svg>\n'
            f'      <span>{service["label"]}</span>\n'
            f"    </a>"
        )
    return "\n".join(buttons)


def meta_click_release(track: dict) -> str | None:
    """この曲のページをMeta広告の計測対象にする場合、TuneCoreのリリースID
    (配信先ボタンのURL /to/{service}/{ID} の末尾)を返す。対象にしない場合は None。
    配信先ボタンがまだ無い曲(配信開始前)は対象外で、リンクが取得された後の再生成で対象になる。
    ボタンごとにIDが食い違う場合は、誤った計測を避けるため警告を出して対象から外す
    (ページ自体は通常どおり生成する)。"""
    h = track_hash(track)
    if h in META_CLICK_EXCLUDED:
        return None
    ids = {url.rsplit("/", 1)[-1] for url in (track.get("serviceLinks") or {}).values()}
    if not ids:
        return None
    if len(ids) != 1 or not next(iter(ids)).isdigit():
        print(
            f"[warn] service links of {h} do not share one release id ({sorted(ids)}); "
            "Meta click tracking is left off for this page",
            file=sys.stderr,
        )
        return None
    return ids.pop()


def render_track_page(track: dict) -> str:
    d = date.fromisoformat(track["releaseDate"])
    release_id = meta_click_release(track)

    return TRACK_PAGE_TEMPLATE.format(
        title=escape_html(track["title"]),
        jacket=track["jacket"],
        date_label=d.strftime("%Y.%m.%d"),
        buttons_html=render_service_buttons(track),
        link_url=track["linkUrl"],
        meta_attrs=(
            f' data-meta-song="{track_hash(track)}" data-meta-release="{release_id}"'
            if release_id
            else ""
        ),
        meta_notice=META_NOTICE_HTML if release_id else "",
        meta_script=META_SCRIPT_HTML if release_id else "",
    )


def write_track_pages(tracks: list[dict]) -> None:
    MUSIC_DIR.mkdir(parents=True, exist_ok=True)
    for t in tracks:
        dest = MUSIC_DIR / f"{track_hash(t)}.html"
        dest.write_text(render_track_page(t), encoding="utf-8")


def regenerate_all() -> int:
    """TuneCoreの曲一覧そのものへは問い合わせず、既存の data/tracks.json から
    index.html・music.html・曲ごとのページを全て再生成する
    (テンプレートを直した後や、初回のバックフィルに使う)。
    ただし各曲の配信サービスリンクがまだ無い場合は linkco.re から取得する。"""
    known = load_known_tracks()
    if not known:
        print("[error] data/tracks.json is empty", file=sys.stderr)
        return 1

    if ensure_service_links(known):
        TRACKS_JSON.write_text(
            json.dumps(known, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    update_index_html(known)
    update_music_html(known)
    write_track_pages(known)
    print(f"Regenerated index.html, music.html and {len(known)} track page(s) from data/tracks.json.")
    return 0


def main() -> int:
    if "--regenerate" in sys.argv:
        return regenerate_all()

    print(f"Fetching {ARTIST_URL} ...")
    html = fetch(ARTIST_URL).decode("utf-8", errors="replace")

    scraped = scrape_current_tracks(html)
    if not scraped:
        print("[error] no tracks parsed from TuneCore page (site structure may have changed)", file=sys.stderr)
        return 1

    known = load_known_tracks()
    existing_hashes = known_hashes(known)
    excluded_hashes = load_excluded_hashes()

    new_tracks = [
        t for t in scraped
        if t["hash"] not in existing_hashes and t["hash"] not in excluded_hashes
    ]
    # 直近・配信予定の曲のジャケットが後から差し替わっていないか確認する(known を直接更新する)
    refreshed = refresh_recent_jackets(known, scraped)
    if not new_tracks and not refreshed:
        print("No new tracks. Nothing to do.")
        return 0

    if new_tracks:
        print(f"Found {len(new_tracks)} new track(s): {[t['title'] for t in new_tracks]}")

    updated = list(known)
    for t in new_tracks:
        jacket = download_artwork(t["artworkUrl"], t["hash"])
        if not jacket:
            print(f"[warn] skipping '{t['title']}' this run (artwork download failed, will retry next run)")
            continue
        updated.append(
            {
                "title": t["title"],
                "releaseDate": t["releaseDate"],
                "linkUrl": t["linkUrl"],
                "jacket": jacket,
            }
        )

    if len(updated) == len(known) and not refreshed:
        print("No track could be added (all downloads failed). Nothing to commit.")
        return 0

    ensure_service_links(updated)

    updated.sort(key=lambda t: t["releaseDate"], reverse=True)
    TRACKS_JSON.write_text(
        json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    update_index_html(updated)
    update_music_html(updated)
    write_track_pages(updated)

    print(
        f"Updated data/tracks.json, index.html, music.html and track pages "
        f"({len(updated) - len(known)} new track(s), jackets replaced: {refreshed})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
