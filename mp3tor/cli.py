"""mp3tor command line.

    mp3tor <youtube-url> [<youtube-url> ...]

Downloads the best available audio stream with yt-dlp, converts it to MP3 with
ffmpeg and writes ``~/<video title>.mp3``.

Reliability measures, in order of how often they matter in practice:

* yt-dlp is used as a library and pinned to a recent release. YouTube changes
  constantly; when a download fails, mp3tor upgrades yt-dlp inside its own
  environment and retries once, automatically.
* The Deno JS runtime and yt-dlp's challenge-solver scripts are installed as
  Python dependencies, so YouTube's signature/n-challenges are solved locally.
  Node is enabled as a fallback runtime if it is on PATH.
* Aggressive retry settings for network, fragments and extraction.
* ffmpeg is auto-installed through Homebrew if missing.
* Partial files go to a temp folder; only the finished MP3 lands in ~.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__

RETRIED_ENV = "MP3TOR_RETRIED_AFTER_UPDATE"
COOKIES_ENV = "MP3TOR_COOKIES_FROM_BROWSER"
YTDLP_SPEC = "yt-dlp[default,deno]"
BOT_MARKERS = ("not a bot", "sign in to confirm", "login required", "age-restricted", "age restricted")
# Errors that no yt-dlp update will fix; do not waste a retry on them.
FINAL_MARKERS = BOT_MARKERS + ("video unavailable", "video is unavailable", "private video", "has been removed",
                               "is not a valid url", "unsupported url", "members-only", "copyright")


def log(msg: str) -> None:
    print(f"mp3tor: {msg}", file=sys.stderr, flush=True)


def die(msg: str, code: int = 1) -> "NoReturn":
    log(msg)
    sys.exit(code)


# --------------------------------------------------------------------------- deps

def find_uv() -> str | None:
    return shutil.which("uv") or next(
        (str(p) for p in (Path.home() / ".local/bin/uv", Path("/opt/homebrew/bin/uv")) if p.is_file()),
        None,
    )


def ensure_ffmpeg() -> None:
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        return
    brew = shutil.which("brew") or next(
        (p for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if os.path.isfile(p)), None
    )
    if not brew:
        die("ffmpeg is required but not installed, and Homebrew was not found. "
            "Install Homebrew (https://brew.sh) then run: brew install ffmpeg")
    log("ffmpeg not found; installing it with Homebrew (one time, may take a few minutes)...")
    subprocess.run([brew, "install", "ffmpeg"], check=False)
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        die("could not install ffmpeg automatically. Run `brew install ffmpeg` and try again.")


def update_ytdlp() -> bool:
    """Upgrade yt-dlp + its JS solver + Deno inside mp3tor's own environment."""
    uv = find_uv()
    if not uv:
        log("cannot self-update: `uv` not found (https://docs.astral.sh/uv/).")
        return False
    cmd = [uv, "pip", "install", "--python", sys.executable, "--upgrade", YTDLP_SPEC]
    log("updating yt-dlp: " + " ".join(cmd[1:]))
    return subprocess.run(cmd, check=False).returncode == 0


def versions() -> str:
    import yt_dlp
    ff = "missing"
    if shutil.which("ffmpeg"):
        out = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, check=False).stdout
        ff = out.split("\n", 1)[0].replace("ffmpeg version ", "").split(" ", 1)[0] if out else "unknown"
    deno = shutil.which("deno", path=os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", "")]))
    return (f"mp3tor {__version__}\n"
            f"yt-dlp {yt_dlp.version.__version__}\n"
            f"ffmpeg {ff}\n"
            f"deno {deno or 'missing (node will be used if available)'}\n"
            f"python {sys.executable}")


# ------------------------------------------------------------------------ download

def build_opts(args: argparse.Namespace, temp_dir: str) -> dict:
    quality = "0" if args.bitrate == "best" else str(args.bitrate)  # "0" = LAME -V0 VBR
    opts = {
        "format": "bestaudio/best",
        "outtmpl": {"default": "%(title)s.%(ext)s"},
        "paths": {"home": str(args.out), "temp": temp_dir},
        "noplaylist": True,
        "windowsfilenames": False,
        "restrictfilenames": False,
        "trim_file_name": 200,
        # retries
        "retries": 10,
        "fragment_retries": 10,
        "extractor_retries": 5,
        "file_access_retries": 5,
        "skip_unavailable_fragments": False,   # never silently produce a file with holes
        "socket_timeout": 30,
        "concurrent_fragment_downloads": 4,
        # YouTube JS challenges: deno ships with mp3tor; node used if present
        "js_runtimes": {"deno": {}, "node": {}},
        "remote_components": ["ejs:github"],   # fallback if solver scripts ever mismatch
        # mp3 conversion + tags
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": quality},
            {"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": False, "add_infojson": False},
        ],
        "overwrites": True,
        "quiet": args.quiet,
        "noprogress": args.quiet,
        "no_warnings": args.quiet,
        "ignoreerrors": False,
    }
    if args.cookies_from_browser:
        opts["cookiesfrombrowser"] = (args.cookies_from_browser, None, None, None)
    return opts


def final_path_for(ydl, info: dict) -> Path:
    base = os.path.splitext(ydl.prepare_filename(info))[0]
    return Path(base + ".mp3")


def download_one(ydl, info: dict, args: argparse.Namespace) -> Path:
    """Download + convert one (already extracted) video. Returns the MP3 path."""
    target = final_path_for(ydl, info)
    if target.exists() and not args.force:
        log(f"already there, skipping (use --force to redo): {target}")
        return target
    # Re-process a clean copy exactly like `yt-dlp --load-info-json` does.
    clean = ydl.sanitize_info(info, remove_private_keys=True)
    result = ydl.process_ie_result(clean, download=True)
    for dl in (result or {}).get("requested_downloads") or []:
        fp = dl.get("filepath")
        if fp and os.path.exists(fp):
            return Path(fp)
    if target.exists():
        return target
    raise RuntimeError(f"download finished but the file is not where expected: {target}")


def run(url: str, args: argparse.Namespace, temp_dir: str) -> list[Path]:
    import yt_dlp

    with yt_dlp.YoutubeDL(build_opts(args, temp_dir)) as ydl:
        info = ydl.extract_info(url, download=False)
        if info is None:
            raise RuntimeError("could not extract video info")
        entries = [e for e in (info.get("entries") or []) if e] if info.get("_type") == "playlist" else [info]
        if not entries:
            raise RuntimeError("nothing to download (empty playlist?)")
        return [download_one(ydl, e, args) for e in entries]


# ----------------------------------------------------------------------------- cli

def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="mp3tor",
        description="YouTube URL in, MP3 in your home folder out.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"""examples:
  mp3tor https://www.youtube.com/watch?v=dQw4w9WgXcQ
  mp3tor -b 320 https://youtu.be/dQw4w9WgXcQ
  mp3tor --cookies-from-browser chrome <age-restricted url>

environment:
  {COOKIES_ENV}   default for --cookies-from-browser (chrome, safari, firefox, brave, edge...)
""",
    )
    p.add_argument("urls", nargs="*", metavar="URL", help="YouTube video URL(s)")
    p.add_argument("-o", "--out", type=Path, default=Path.home(), metavar="DIR",
                   help="output folder (default: ~)")
    p.add_argument("-b", "--bitrate", default="best", metavar="KBPS",
                   help="mp3 bitrate, e.g. 128, 192, 320, or 'best' (VBR -V0, default)")
    p.add_argument("-f", "--force", action="store_true", help="re-download even if the mp3 already exists")
    p.add_argument("-q", "--quiet", action="store_true", help="only print the resulting path(s)")
    p.add_argument("--cookies-from-browser", default=os.environ.get(COOKIES_ENV) or None, metavar="BROWSER",
                   help="use the browser's YouTube login (needed for age-restricted/private videos)")
    p.add_argument("--no-auto-update", action="store_true", help="do not update yt-dlp and retry on failure")
    p.add_argument("--update", action="store_true", help="update yt-dlp now and exit")
    p.add_argument("-V", "--version", action="store_true", help="print versions and exit")
    args = p.parse_args(argv)
    if args.bitrate != "best" and not args.bitrate.isdigit():
        p.error("--bitrate must be a number of kbps or 'best'")
    if not args.update and not args.version and not args.urls:
        p.error("give me at least one YouTube URL")
    return args


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.version:
        print(versions())
        return
    if args.update:
        sys.exit(0 if update_ytdlp() else 1)

    ensure_ffmpeg()
    args.out = args.out.expanduser().resolve()
    args.out.mkdir(parents=True, exist_ok=True)

    import yt_dlp

    temp_dir = tempfile.mkdtemp(prefix="mp3tor-")
    done: list[Path] = []
    failed: list[tuple[str, str]] = []
    try:
        for url in args.urls:
            try:
                done.extend(run(url, args, temp_dir))
            except (yt_dlp.utils.DownloadError, RuntimeError) as e:
                failed.append((url, str(e)))
                log(f"FAILED {url}\n  {e}")
    except KeyboardInterrupt:
        die("interrupted", 130)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    retryable = [u for u, err in failed if not any(m in err.lower() for m in FINAL_MARKERS)]
    if retryable and not args.no_auto_update and not os.environ.get(RETRIED_ENV):
        log("a download failed. YouTube changes often, so updating yt-dlp and retrying once...")
        if update_ytdlp():
            os.environ[RETRIED_ENV] = "1"
            # Same arguments again: finished files are detected and skipped.
            os.execv(sys.executable, [sys.executable, "-m", "mp3tor", *sys.argv[1:]])
        log("update failed; not retrying.")

    for path in done:
        print(path)
    if failed:
        for url, err in failed:
            if any(m in err.lower() for m in BOT_MARKERS):
                log(f"hint: YouTube wants a login for {url}. Retry with --cookies-from-browser chrome "
                    f"(or safari/firefox), or set {COOKIES_ENV}=chrome.")
        die(f"{len(failed)} of {len(args.urls)} failed.")


if __name__ == "__main__":
    main()
