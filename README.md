# mp3tor

I'm fcking tired of useless web apps that are supposed to download mp3 from youtube videos and they fail shamefully and make me lose my time.

```
mp3tor https://www.youtube.com/watch?v=jNQXAC9IVRw
```

→ `~/Me at the zoo.mp3`, with title/artist tags. Nothing else.

## Install (macOS)

```
./install.sh
```

That installs ffmpeg with Homebrew (if missing), then `mp3tor` as an isolated
global command with [uv](https://docs.astral.sh/uv/) (launcher in `~/.local/bin`).

## Usage

```
mp3tor URL [URL ...]
  -o, --out DIR               output folder (default: ~)
  -b, --bitrate KBPS          128 / 192 / 320, or "best" (VBR -V0, default)
  -f, --force                 re-download even if the mp3 already exists
  -q, --quiet                 only print the resulting path(s)
      --cookies-from-browser  chrome / safari / firefox ... for age-restricted or private videos
                              (or export MP3TOR_COOKIES_FROM_BROWSER=chrome once)
      --update                update yt-dlp now
  -V, --version               show mp3tor / yt-dlp / ffmpeg / deno versions
```

A playlist URL downloads every video in it; a video URL that carries a
`&list=` parameter downloads only that video.

## Stack, and why it should not fail

| piece | role |
|---|---|
| [yt-dlp](https://github.com/yt-dlp/yt-dlp) | the only YouTube downloader that keeps up with YouTube. Used as a Python library, pinned to a current release. |
| yt-dlp-ejs + Deno | YouTube now requires running JavaScript to unlock streams. The solver scripts and the Deno runtime are installed as Python wheels, so there is nothing to set up. Node is used as a fallback if present. |
| ffmpeg | converts the best audio stream to MP3 and writes the tags. |
| uv | isolated environment and global command, no system Python pollution. |

Built-in resilience:

- **Self-healing.** Nearly every yt-dlp failure is YouTube having changed
  something. When a download fails, mp3tor upgrades yt-dlp inside its own
  environment and retries once, automatically. Errors that no update fixes
  (video unavailable, private, needs login) skip the retry.
- **Retries everywhere:** 10 for HTTP, 10 per fragment, 5 for extraction, and
  no silently skipped fragments, so a finished file is never missing pieces.
- **Clean output.** Partial downloads live in a temp folder; only the finished
  MP3 is moved into `~`. An existing MP3 is detected and skipped.
- **ffmpeg auto-install** through Homebrew if it is ever missing.
- **Login fallback.** Age-restricted or private videos work with
  `--cookies-from-browser chrome` (yt-dlp reads your browser's YouTube session).

## Development

```
uv tool install --force .    # reinstall after editing
mp3tor -V                    # check what is installed
```
