import click
from rich.console import Console

console = Console()


@click.command("download")
@click.argument("url")
@click.option("-o", "--output-dir", default=".", show_default=True, help="Output directory")
@click.option("--filename", default=None, help="Output filename template (default: video title)")
@click.option(
    "--audio-only",
    is_flag=True,
    default=False,
    help="Extract audio only as MP3 (useful for transcription)",
)
@click.option(
    "--quality",
    type=click.Choice(["best", "1080p", "720p", "480p"]),
    default="best",
    show_default=True,
    help="Video quality (ignored with --audio-only)",
)
def download(url, output_dir, filename, audio_only, quality):
    """Download a video or audio from YouTube (or other sites).

    URL is the video URL to download.

    Use --audio-only to extract MP3 audio for transcription:

    \b
    subtitle download <url> --audio-only -o ./audio
    subtitle transcribe ./audio/video.mp3 --language zh
    """
    from ..core.downloader import download as _download

    mode = "audio (MP3)" if audio_only else f"video ({quality})"
    console.print(f"[bold]Downloading:[/bold] {url}")
    console.print(f"  Mode: {mode}  Output dir: {output_dir}")

    try:
        result = _download(
            url=url,
            output_dir=output_dir,
            filename=filename,
            audio_only=audio_only,
            quality=quality,
        )
        console.print(f"[green]Done.[/green] Saved to: {result}")
    except Exception as e:
        console.print(f"[red]Error:[/red] {e}")
        raise SystemExit(1)
