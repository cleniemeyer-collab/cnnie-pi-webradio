"""Read-only local TV catalogue; no changes to the radio station store."""
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from station_store import station_slug

PRIORITY = ("das erste", "zdf", "swr rp", "arte", "rtl", "sat.1")
PUBLIC_CHANNELS = frozenset({
    "das erste", "zdf", "zdfinfo", "zdfneo", "arte", "phoenix", "3sat",
    "kika", "tagesschau24", "hr-fernsehen", "one", "ard alpha", "sr fernsehen",
    "br", "mdr", "wdr", "ndr", "rbb", "swr",
})
PUBLIC_REGIONAL_PREFIXES = ("mdr ", "wdr ", "ndr ", "br ", "rbb ", "swr ")
REGIONAL = ("MDR ", "WDR ", "NDR ", "BR ", "rbb ", "hr-", "SR ", "SWR ")


def software_blend_ids(probe_file):
    """Only select the measured format validated on RTL, SAT.1 and ProSieben."""
    try:
        document = json.loads(Path(probe_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    stations = document.get("stations") if isinstance(document, dict) else None
    if not isinstance(stations, dict):
        return set()
    selected = set()
    for station_id, record in stations.items():
        if not isinstance(record, dict) or record.get("error"):
            continue
        videos = record.get("video")
        if not isinstance(videos, list) or len(videos) != 1 or not isinstance(videos[0], dict):
            continue
        video = videos[0]
        if (video.get("codec_name") == "h264"
                and video.get("width") == 720 and video.get("height") == 576
                and video.get("field_order") == "tt"
                and video.get("avg_frame_rate") == "25/1"):
            selected.add(station_id)
    return selected


def load_tv_stations(path, probe_file=None):
    if probe_file is None:
        probe_file = Path(__file__).with_name("tv_stream_probe.json")
    blend_ids = software_blend_ids(probe_file)
    records = []
    name = None
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if line.startswith("#EXTINF:"):
            name = line.partition(",")[2].strip()
        elif line and not line.startswith("#"):
            if name and urlsplit(line).scheme == "rtsp" and urlsplit(line).hostname:
                display_name = re.sub(r"\s+HD\b", "", name)
                station_id = "tv-" + hashlib.sha256(line.encode()).hexdigest()[:20]
                records.append({
                    "id": station_id,
                    "name": display_name,
                    "original_name": name,
                    # The URL hash prevents reusing a profile for a changed stream.
                    "software_blend": station_id in blend_ids and not re.search(r"\s+HD\b", name, re.IGNORECASE),
                    "audio_url": line,
                    "logo_file": "logos/tv/" + station_slug(display_name) + ".png",
                })
            name = None
    def channel_key(record):
        name = re.sub(r"\s+(?:HD|SD)\b", "", record["original_name"], flags=re.IGNORECASE)
        return " ".join(name.casefold().split())

    def is_hd(record):
        return re.search(r"\s+HD\b", record["original_name"], re.IGNORECASE) is not None

    def is_public(record):
        key = channel_key(record)
        return key in PUBLIC_CHANNELS or key.startswith(PUBLIC_REGIONAL_PREFIXES)

    # Keep HD only for known public broadcasters. Never fall back to private HD,
    # even when the playlist has no SD alternative for that channel.
    records = [record for record in records if not is_hd(record) or is_public(record)]
    hd_channels = {channel_key(record) for record in records if is_hd(record)}
    records = [record for record in records
               if is_hd(record) or channel_key(record) not in hd_channels]

    def rank(record):
        original = record["original_name"]
        key = channel_key(record)
        if key in PRIORITY:
            return (0, PRIORITY.index(key))
        return (1 if original.startswith(REGIONAL) else 2, 0)
    return sorted(records, key=rank)


def vlc_arguments(url, software_blend=False):
    if urlsplit(url).scheme != "rtsp":
        raise ValueError("TV benötigt eine RTSP-Adresse")
    video_options = (
        ["--avcodec-hw=none", "--avcodec-codec=h264", "--avcodec-threads=4",
         "--deinterlace=1", "--deinterlace-mode=blend", "--swscale-mode=0"]
        if software_blend else ["--deinterlace=0"]
    )
    return [
        "-I", "dummy", "--ignore-config", "--no-spu", "--no-osd",
        "--no-video-title-show", "--no-disable-screensaver",
        "--vout=fb", "--fbdev=/dev/fb0", "--no-fb-tty",
        # VLC's automatic deinterlacer crashes with V4L2/DRM frames on this Pi.
        *video_options,
        "--aout=pulse", "--no-spdif", "--gain=1.0",
        "--network-caching=1000", "--play-and-exit",
        "satip://" + url[len("rtsp://"):],
    ]
